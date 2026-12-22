from datetime import timedelta
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from discordbot.models import DiscordMembershipSource
from org.discord_sync import health, sources
from org.discord_sync.gates import request_member_check
from org.models import (
    Organization,
    OrgDiscordMembershipCheck,
    OrgDiscordMembershipSync,
    OrgLog,
)

GUILD = "900000000000000070"
LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


@override_settings(CACHES=LOCMEM_CACHE)
class SourceTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.org = Organization.objects.create(
            name="Sync source", discord_server_id=GUILD
        )
        self.sync = OrgDiscordMembershipSync.objects.create(
            organization=self.org,
            enabled=True,
            guild_id=GUILD,
            generation=1,
            state="pending",
        )

    def claim(
        self, token: str | None = None
    ) -> sources.SourceClaim | sources.SourceConflict:
        return sources.claim(
            GUILD, producer_label="synthetic", current_owner_token=token
        )

    def test_claim_creates_new_epoch_each_time(self) -> None:
        first = self.claim()
        second = self.claim(first.owner_token)
        self.assertNotEqual(first.epoch, second.epoch)
        self.assertNotEqual(first.owner_token, second.owner_token)
        self.sync.refresh_from_db()
        self.assertIsNotNone(self.sync.next_reconcile_at)

    def test_non_owner_cannot_replace_live_owner(self) -> None:
        first = self.claim()
        self.assertIsInstance(self.claim(), sources.SourceConflict)
        self.assertEqual(DiscordMembershipSource.objects.get().epoch, first.epoch)

    def test_owner_rotation_with_token(self) -> None:
        first = self.claim()
        rotated = self.claim(first.owner_token)
        self.assertIsInstance(rotated, sources.SourceClaim)
        self.assertFalse(
            sources.heartbeat(
                GUILD, epoch=first.epoch, owner_token=first.owner_token, available=True
            )
        )
        self.assertTrue(
            sources.heartbeat(
                GUILD,
                epoch=rotated.epoch,
                owner_token=rotated.owner_token,
                available=True,
            )
        )

    def test_claim_after_lease_expiry(self) -> None:
        first = self.claim()
        DiscordMembershipSource.objects.update(
            owner_lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        self.assertNotEqual(self.claim().epoch, first.epoch)

    def test_retired_epoch_rejects_late_heartbeat_and_result(self) -> None:
        claim = self.claim()
        check = OrgDiscordMembershipCheck.objects.create(
            organization=self.org,
            discord_id="900000000000000011",
            origin="hint",
            generation=1,
            state="claimed",
            source_epoch=claim.epoch,
        )
        self.assertTrue(
            sources.heartbeat(
                GUILD, epoch=claim.epoch, owner_token=claim.owner_token, available=False
            )
        )
        self.assertFalse(
            sources.heartbeat(
                GUILD, epoch=claim.epoch, owner_token=claim.owner_token, available=True
            )
        )
        source = DiscordMembershipSource.objects.get()
        check.refresh_from_db()
        self.assertFalse(source.available)
        self.assertEqual(check.state, "stale")
        self.assertIsNotNone(source.retired_at)

    def test_wrong_token_or_epoch_noop(self) -> None:
        claim = self.claim()
        self.assertFalse(
            sources.heartbeat(
                GUILD, epoch=uuid4(), owner_token=claim.owner_token, available=True
            )
        )
        self.assertFalse(
            sources.heartbeat(
                GUILD, epoch=claim.epoch, owner_token="wrong", available=True
            )
        )

    def test_dropped_hints_degrade_and_request_repair(self) -> None:
        claim = self.claim()
        now = timezone.now()
        OrgDiscordMembershipSync.objects.filter(pk=self.sync.pk).update(
            state="healthy",
            last_attempt_at=now,
            last_success_at=now,
            next_reconcile_at=now + timedelta(hours=1),
        )
        revision = DiscordMembershipSource.objects.get().observation_revision
        self.assertTrue(
            sources.heartbeat(
                GUILD,
                epoch=claim.epoch,
                owner_token=claim.owner_token,
                available=True,
                hints_dropped=True,
            )
        )
        self.sync.refresh_from_db()
        source = DiscordMembershipSource.objects.get()
        self.assertEqual(source.observation_revision, revision + 1)
        self.assertLessEqual(self.sync.next_reconcile_at, timezone.now())
        self.assertEqual(
            health.derive(self.sync, source, timezone.now()),
            ("degraded", "repair_incomplete"),
        )
        self.assertTrue(
            OrgLog.objects.filter(
                organization=self.org,
                action="discord_sync_failed",
                details__reason="repair_incomplete",
            ).exists()
        )

    def test_retired_epoch_dropped_hints_heartbeat_is_ignored(self) -> None:
        claim = self.claim()
        sources.heartbeat(
            GUILD, epoch=claim.epoch, owner_token=claim.owner_token, available=False
        )
        OrgDiscordMembershipSync.objects.filter(pk=self.sync.pk).update(
            state="healthy", reason=None
        )
        revision = DiscordMembershipSource.objects.get().observation_revision
        self.assertFalse(
            sources.heartbeat(
                GUILD,
                epoch=claim.epoch,
                owner_token=claim.owner_token,
                available=True,
                hints_dropped=True,
            )
        )
        self.sync.refresh_from_db()
        source = DiscordMembershipSource.objects.get()
        self.assertEqual((self.sync.state, self.sync.reason), ("healthy", None))
        self.assertEqual(source.observation_revision, revision)
        self.assertIsNotNone(source.retired_at)
        self.assertFalse(source.available)

    def test_hint_increments_revision_and_enqueues_per_enabled_org_only(self) -> None:
        other = Organization.objects.create(name="Disabled", discord_server_id=GUILD)
        OrgDiscordMembershipSync.objects.create(organization=other, guild_id=GUILD)
        claim = self.claim()
        with self.captureOnCommitCallbacks(execute=True):
            result = sources.record_hint(
                GUILD,
                epoch=claim.epoch,
                owner_token=claim.owner_token,
                discord_id="900000000000000011",
                delivery_id="delivery",
            )
        self.assertEqual(result.revision, 2)
        self.assertEqual(len(result.checks), 1)
        check = OrgDiscordMembershipCheck.objects.get()
        self.assertEqual(
            (check.organization_id, check.user_id, check.source_epoch),
            (self.org.pk, None, None),
        )
        duplicate = sources.record_hint(
            GUILD,
            epoch=claim.epoch,
            owner_token=claim.owner_token,
            discord_id="900000000000000011",
            delivery_id="delivery",
        )
        self.assertEqual(duplicate.revision, 2)
        self.assertEqual(duplicate.checks, [])
        self.assertEqual(DiscordMembershipSource.objects.get().observation_revision, 2)

    def test_health_matrix(self) -> None:
        now = timezone.now()
        source = DiscordMembershipSource(
            guild_id=GUILD,
            epoch=uuid4(),
            available=True,
            available_until=now + timedelta(seconds=90),
            owner_lease_expires_at=now + timedelta(seconds=90),
        )
        for enabled, state, attempt, success, live, expected in [
            (False, "disabled", None, None, True, ("disabled", None)),
            (True, "pending", None, None, True, ("pending", None)),
            (True, "healthy", now, now, True, ("healthy", None)),
            (True, "healthy", now, now, False, ("degraded", "source_stale")),
            (
                True,
                "healthy",
                now - timedelta(minutes=31),
                now - timedelta(minutes=31),
                True,
                ("degraded", "worker_stale"),
            ),
            (True, "degraded", now, now, True, ("degraded", "repair_incomplete")),
        ]:
            with self.subTest(expected=expected):
                self.sync.enabled = enabled
                self.sync.state = state
                self.sync.reason = "repair_incomplete" if state == "degraded" else None
                self.sync.last_attempt_at = attempt
                self.sync.last_success_at = success
                source.available = live
                self.assertEqual(health.derive(self.sync, source, now), expected)

    def test_unknown_hint_uses_userless_check_gate(self) -> None:
        check = request_member_check(
            self.org, None, origin="hint", discord_id="900000000000000011"
        )
        self.assertEqual(
            (check.user_id, check.generation, check.discord_id),
            (None, 1, "900000000000000011"),
        )

    @patch("org.discord_sync.sources.log")
    def test_source_transition_logs_have_context_without_credentials(
        self, log: MagicMock
    ) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            first = self.claim()
            self.claim()
            sources.record_hint(
                GUILD,
                epoch=first.epoch,
                owner_token=first.owner_token,
                discord_id="900000000000000011",
                delivery_id="log-test",
            )
        sources.record_hint(
            GUILD,
            epoch=first.epoch,
            owner_token=first.owner_token,
            discord_id="900000000000000011",
            delivery_id="log-test",
        )
        sources.heartbeat(
            GUILD, epoch=first.epoch, owner_token=first.owner_token, available=False
        )
        sources.heartbeat(
            GUILD, epoch=first.epoch, owner_token=first.owner_token, available=True
        )
        expected = {
            "membership_source_claimed",
            "membership_source_claim_rejected",
            "membership_source_hint_duplicate",
            "membership_source_retired",
            "membership_source_heartbeat_rejected",
        }
        calls = log.info.call_args_list + log.warning.call_args_list
        self.assertEqual({call.args[0] for call in calls}, expected)
        source = DiscordMembershipSource.objects.get(guild_id=GUILD)
        for call in calls:
            self.assertEqual(call.kwargs["system"], "discord")
            self.assertEqual(call.kwargs["subsystem"], "members")
            self.assertEqual(call.kwargs["guild_id"], GUILD)
            self.assertEqual(call.kwargs["epoch"], str(first.epoch))
            self.assertIn("revision", call.kwargs)
            self.assertTrue("outcome" in call.kwargs or "reason" in call.kwargs)
            self.assertNotIn(first.owner_token, str(call))
            self.assertNotIn(source.owner_token_hash, str(call))
