from uuid import uuid4

from django.conf import settings
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from app.models import CustomUser
from discordbot import membership_limits as limits
from discordbot.models import DiscordMembershipSource
from org.models import (
    Organization,
    OrgDiscordMembershipCheck,
    OrgDiscordMembershipRun,
    OrgDiscordMembershipRunPage,
    OrgDiscordMembershipSync,
    OrgUser,
)


class MembershipSyncModelTests(TestCase):
    def setUp(self) -> None:
        self.org = Organization.objects.create(name="Membership sync models")
        self.user = CustomUser.objects.create(username="sync_model_member")

    def test_existing_org_users_default_active(self) -> None:
        member = OrgUser.objects.create(organization=self.org, user=self.user)
        member.refresh_from_db()
        self.assertIs(member.is_active, True)
        self.assertIsNone(member.deactivated_at)
        self.assertEqual(member.deactivation_reason, "")

    def test_active_queryset_excludes_inactive(self) -> None:
        OrgUser.objects.create(organization=self.org, user=self.user)
        other = CustomUser.objects.create(username="sync_model_departed")
        OrgUser.objects.create(organization=self.org, user=other, is_active=False)
        self.assertEqual(OrgUser.objects.active().count(), 1)
        self.assertEqual(OrgUser.objects.count(), 2)
        self.assertEqual(self.org.members.count(), 2)

    def test_missing_sync_row_reads_disabled(self) -> None:
        sync = OrgDiscordMembershipSync.for_org(self.org)
        self.assertIs(sync.enabled, False)
        self.assertEqual(sync.state, "disabled")
        self.assertIsNone(sync.pk)
        self.assertFalse(OrgDiscordMembershipSync.objects.exists())

    def test_existing_sync_row_is_returned(self) -> None:
        sync = OrgDiscordMembershipSync.objects.create(
            organization=self.org, enabled=True
        )
        self.assertEqual(OrgDiscordMembershipSync.for_org(self.org).pk, sync.pk)
        self.assertTrue(OrgDiscordMembershipSync.for_org(self.org).enabled)

    def test_summary_defaults_are_complete_and_independent(self) -> None:
        first = OrgDiscordMembershipSync(organization=self.org)
        second = OrgDiscordMembershipSync(organization=self.org)
        expected = dict.fromkeys(
            [
                "added",
                "reactivated",
                "deactivated",
                "protected",
                "unlinked_unchanged",
                "failed",
            ],
            0,
        )
        self.assertEqual(first.last_summary, expected)
        self.assertEqual(OrgDiscordMembershipRun().summary, expected)
        first.last_summary["added"] = 1
        self.assertEqual(second.last_summary, expected)

    def test_source_guild_unique(self) -> None:
        source = DiscordMembershipSource.objects.create(guild_id="900000000000000001")
        self.assertIsNone(source.epoch)
        self.assertFalse(source.available)
        self.assertEqual(source.observation_revision, 0)
        with self.assertRaises(IntegrityError), transaction.atomic():
            DiscordMembershipSource.objects.create(guild_id=source.guild_id)

    def test_run_page_unique_index(self) -> None:
        run = OrgDiscordMembershipRun.objects.create(
            organization=self.org,
            guild_id="900000000000000001",
            generation=1,
            source_epoch=uuid4(),
            source_revision=0,
            lease_expires_at=timezone.now(),
            expires_at=timezone.now(),
        )
        OrgDiscordMembershipRunPage.objects.create(
            run=run, page_index=0, members=[], digest="a" * 64
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            OrgDiscordMembershipRunPage.objects.create(
                run=run, page_index=0, members=[], digest="b" * 64
            )

    def test_check_fences_unset_until_claim(self) -> None:
        check = OrgDiscordMembershipCheck.objects.create(
            organization=self.org,
            discord_id="900000000000000002",
            origin="hint",
            generation=1,
        )
        self.assertIsNone(check.source_epoch)
        self.assertIsNone(check.baseline_revision)
        self.assertIsNone(check.claimed_at)
        self.assertIsNone(check.claimed_until)
        self.assertIsNone(check.user_id)

    def test_pending_check_unique_per_org_identity_origin(self) -> None:
        values = dict(
            organization=self.org,
            discord_id="900000000000000002",
            origin="hint",
            generation=1,
        )
        check = OrgDiscordMembershipCheck.objects.create(**values)
        with self.assertRaises(IntegrityError), transaction.atomic():
            OrgDiscordMembershipCheck.objects.create(**values)
        check.state = "done"
        check.save(update_fields=["state"])
        OrgDiscordMembershipCheck.objects.create(**values)
        OrgDiscordMembershipCheck.objects.create(**{**values, "origin": "grant"})

    def test_new_models_are_not_cached(self) -> None:
        for label in [
            "org.orgdiscordmembershipsync",
            "org.orgdiscordmembershiprun",
            "org.orgdiscordmembershiprunpage",
            "org.orgdiscordmembershipcheck",
            "discordbot.discordmembershipsource",
        ]:
            self.assertNotIn(label, settings.CACHEOPS)


class MembershipLimitsTests(SimpleTestCase):
    def test_limits_constants(self) -> None:
        expected = {
            "MAX_PAGES": 100,
            "PAGE_SIZE": 1000,
            "MAX_RAW_MEMBERS": 100_000,
            "FETCH_BUDGET_S": 240,
            "PAGE_TIMEOUT_S": 10,
            "UPLOAD_PAGE_SIZE": 250,
            "MAX_BODY_BYTES": 512 * 1024,
            "CHECK_BATCH": 25,
            "CHECK_CONCURRENCY": 2,
            "CHECK_RESULT_WINDOW_S": 30,
            "RUN_EXPIRY_S": 600,
            "RUN_LEASE_S": 90,
            "HEARTBEAT_S": 30,
            "AVAILABILITY_LEASE_S": 90,
            "DISPATCH_INTERVAL_S": 60,
            "DISPATCH_EXPIRES_S": 60,
            "DISPATCH_BATCH": 10,
            "REPAIR_INTERVAL_S": 900,
            "REPAIR_JITTER_S": 60,
            "TASK_SOFT_LIMIT_S": 300,
            "TASK_HARD_LIMIT_S": 360,
            "RETRY_INITIAL_S": 30,
            "RETRY_MAX_S": 900,
            "STAGING_RETENTION_S": 3600,
            "UI_POLL_S": 5,
            "MANUAL_RECONCILE_COOLDOWN_S": 60,
        }
        for name, value in expected.items():
            with self.subTest(name=name):
                self.assertEqual(getattr(limits, name), value)
