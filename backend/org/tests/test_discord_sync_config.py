from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.core import signing
from django.db import transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from discordbot.models import DiscordMembershipSource
from discordbot.services.install import STATE_SALT
from org.discord_sync import config, health, runs
from org.models import (
    Organization,
    OrgDiscordMembershipCheck,
    OrgDiscordMembershipRun,
    OrgDiscordMembershipSync,
    OrgLog,
    OrgUser,
)
from org.models_discord_sync import default_summary

GUILD = "900000000000000070"
OTHER = "900000000000000071"


class ConfigTests(TestCase):
    def setUp(self) -> None:
        self.owner = CustomUser.objects.create(username="sync_owner")
        self.org = Organization.objects.create(
            name="Sync", owner=self.owner, discord_server_id=GUILD
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def enable(self) -> OrgDiscordMembershipSync:
        return config.set_enabled(
            self.org, enabled=True, expected_generation=0, actor=self.owner
        )

    def test_enable_requires_guild(self) -> None:
        self.org.discord_server_id = None
        self.org.save(update_fields=["discord_server_id"])
        sync = OrgDiscordMembershipSync.for_org(self.org)
        with self.assertRaises(config.GuildRequired):
            config.set_enabled(
                self.org,
                enabled=True,
                expected_generation=sync.generation,
                actor=self.owner,
            )

    def test_generation_increments_on_enable_disable_switch(self) -> None:
        sync = self.enable()
        self.assertEqual(sync.generation, 1)
        for guild, generation in [(OTHER, 2), (GUILD, 3)]:
            config.set_linked_guild(self.org, guild_id=guild)
            sync.refresh_from_db()
            self.assertEqual((sync.guild_id, sync.generation), (guild, generation))
        sync = config.set_enabled(
            self.org, enabled=False, expected_generation=3, actor=self.owner
        )
        self.assertEqual((sync.generation, sync.state), (4, "disabled"))

    def test_clearing_guild_disables(self) -> None:
        self.enable()
        config.set_linked_guild(self.org, guild_id=None)
        sync = OrgDiscordMembershipSync.objects.get(organization=self.org)
        self.assertEqual(
            (sync.enabled, sync.guild_id, sync.state), (False, "", "disabled")
        )

    def test_conflict_on_stale_generation(self) -> None:
        self.enable()
        with self.assertRaises(config.ConfigConflict):
            self.enable()

    def test_disable_does_not_reactivate_or_restore_roles(self) -> None:
        self.enable()
        member = OrgUser.objects.create(
            organization=self.org,
            user=self.owner,
            is_active=False,
            deactivation_reason="discord_departure",
        )
        config.set_enabled(
            self.org, enabled=False, expected_generation=1, actor=self.owner
        )
        member.refresh_from_db()
        self.assertFalse(member.is_active)
        self.assertFalse(self.org.staff.exists())

    def stale_work(self) -> OrgDiscordMembershipRun:
        sync = self.enable()
        now = timezone.now()
        run = OrgDiscordMembershipRun.objects.create(
            organization=self.org,
            guild_id=GUILD,
            generation=1,
            source_epoch=uuid4(),
            source_revision=0,
            lease_expires_at=now + timedelta(seconds=90),
            expires_at=now + timedelta(minutes=10),
        )
        sync.current_run = run
        sync.save()
        OrgDiscordMembershipCheck.objects.create(
            organization=self.org,
            discord_id="900000000000000011",
            origin="hint",
            generation=1,
        )
        return run

    def test_raw_save_switch_bumps_generation_atomically(self) -> None:
        run = self.stale_work()
        self.org.discord_server_id = OTHER
        self.org.save(update_fields=["discord_server_id"])
        sync = OrgDiscordMembershipSync.objects.get(organization=self.org)
        run.refresh_from_db()
        self.assertEqual(
            (sync.generation, sync.guild_id, sync.current_run_id, run.state),
            (2, OTHER, None, "stale"),
        )
        self.assertEqual(OrgDiscordMembershipCheck.objects.get().state, "stale")
        config.on_guild_changed(self.org.pk, OTHER)
        sync.refresh_from_db()
        self.assertEqual(sync.generation, 2)

    def test_org_patch_switch_bumps_generation_atomically(self) -> None:
        run = self.stale_work()
        response = self.client.patch(
            f"/api/organizations/{self.org.pk}/",
            {"discord_server_id": OTHER},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        run.refresh_from_db()
        sync = OrgDiscordMembershipSync.objects.get(organization=self.org)
        self.assertEqual(
            (sync.guild_id, sync.generation, run.state), (OTHER, 2, "stale")
        )

    def test_org_patch_aba_increments_each_transition(self) -> None:
        self.enable()
        for guild, generation in [(OTHER, 2), (GUILD, 3)]:
            response = self.client.patch(
                f"/api/organizations/{self.org.pk}/",
                {"discord_server_id": guild},
                format="json",
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                OrgDiscordMembershipSync.objects.get(organization=self.org).generation,
                generation,
            )

    def test_queryset_guild_write_is_fenced(self) -> None:
        self.enable()
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=OTHER)
        self.assertEqual(
            OrgDiscordMembershipSync.objects.get(organization=self.org).generation, 2
        )

    def test_enable_logs_actor(self) -> None:
        self.enable()
        log = OrgLog.objects.get(action="discord_sync_enabled")
        self.assertEqual(log.actor_id, self.owner.pk)

    def test_settings_serializer_cannot_write_sync_fields(self) -> None:
        response = self.client.patch(
            f"/api/organizations/{self.org.pk}/",
            {"enabled": True, "generation": 99},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(OrgDiscordMembershipSync.for_org(self.org).enabled)

    def test_failed_guild_write_rolls_back_generation(self) -> None:
        self.enable()
        with patch(
            "org.signals.reset_org_guild_nicknames", side_effect=RuntimeError("fail")
        ):
            self.org.discord_server_id = OTHER
            with self.assertRaises(RuntimeError), transaction.atomic():
                self.org.save(update_fields=["discord_server_id"])
        self.org.refresh_from_db()
        self.assertEqual(self.org.discord_server_id, GUILD)
        self.assertEqual(
            OrgDiscordMembershipSync.objects.get(organization=self.org).generation, 1
        )

    def test_signal_and_service_bump_once(self) -> None:
        self.enable()
        with self.captureOnCommitCallbacks(execute=True):
            config.set_linked_guild(self.org, guild_id=OTHER)
        config.on_guild_changed(self.org.pk, OTHER)
        self.org.save()
        self.assertEqual(
            OrgDiscordMembershipSync.objects.get(organization=self.org).generation, 2
        )

    def test_unchanged_full_save_does_not_bump(self) -> None:
        self.enable()
        self.org.name = "Renamed"
        self.org.save()
        self.assertEqual(
            OrgDiscordMembershipSync.objects.get(organization=self.org).generation, 1
        )

    @patch("discordbot.services.install._exchanged_guild_id", return_value=OTHER)
    @patch("discordbot.services.install.fetch_bot_guild", return_value={"id": OTHER})
    def test_install_callback_switch_bumps_generation(
        self, _fetch: MagicMock, _exchange: MagicMock
    ) -> None:
        run = self.stale_work()
        client = APIClient()
        client.force_login(self.owner)
        state = signing.dumps(
            {"org": self.org.pk, "user": self.owner.pk}, salt=STATE_SALT
        )
        response: Any = client.get(
            "/api/discord/install/callback/",
            {"state": state, "guild_id": OTHER, "code": "c"},
        )
        self.assertEqual(response.status_code, 302)
        sync = OrgDiscordMembershipSync.objects.get(organization=self.org)
        run.refresh_from_db()
        self.assertEqual(
            (sync.guild_id, sync.generation, run.state), (OTHER, 2, "stale")
        )


class GenerationResultResetTests(TestCase):
    def setUp(self) -> None:
        self.owner = CustomUser.objects.create(username="sync_reset_owner")
        self.org = Organization.objects.create(
            name="Sync reset", owner=self.owner, discord_server_id=GUILD
        )
        self.sync = config.set_enabled(
            self.org, enabled=True, expected_generation=0, actor=self.owner
        )
        self.now = timezone.now()
        self.sync.state = "healthy"
        self.sync.last_attempt_at = self.now - timedelta(minutes=1)
        self.sync.last_success_at = self.now - timedelta(minutes=1)
        self.sync.last_summary = {**default_summary(), "added": 3, "deactivated": 2}
        self.sync.save()
        for guild in (GUILD, OTHER):
            DiscordMembershipSource.objects.create(
                guild_id=guild,
                epoch=uuid4(),
                available=True,
                available_until=self.now + timedelta(seconds=90),
                owner_lease_expires_at=self.now + timedelta(seconds=90),
            )

    def derive(self) -> tuple[str, str | None]:
        sync = OrgDiscordMembershipSync.objects.get(organization=self.org)
        source = DiscordMembershipSource.objects.get(guild_id=sync.guild_id)
        return health.derive(sync, source, timezone.now())

    def assert_reset(self) -> None:
        sync = OrgDiscordMembershipSync.objects.get(organization=self.org)
        self.assertEqual(
            (sync.last_attempt_at, sync.last_success_at, sync.last_summary),
            (None, None, default_summary()),
        )

    def test_reenable_after_recent_success_derives_pending(self) -> None:
        config.set_enabled(
            self.org, enabled=False, expected_generation=1, actor=self.owner
        )
        config.set_enabled(
            self.org, enabled=True, expected_generation=2, actor=self.owner
        )
        self.assert_reset()
        self.assertEqual(self.derive(), ("pending", None))

    def test_guild_switch_with_live_source_derives_pending(self) -> None:
        config.set_linked_guild(self.org, guild_id=OTHER)
        self.assert_reset()
        self.assertEqual(self.derive(), ("pending", None))

    def status_state(self) -> str:
        client = APIClient()
        client.force_authenticate(self.owner)
        response = client.get(
            f"/api/organizations/{self.org.pk}/discord-membership-sync/"
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["state"]

    def test_manual_reconcile_reports_queued_until_claimed(self) -> None:
        self.assertEqual(self.status_state(), "healthy")
        config.request_reconcile(self.org, expected_generation=self.sync.generation)
        self.assertEqual(self.status_state(), "queued")
        self.assertEqual(self.derive(), ("healthy", None))
        self.assertTrue(health.roster_trusted(self.org.pk, GUILD, timezone.now()))
        runs.claim_due(now=timezone.now() + timedelta(seconds=1), guild_id=GUILD)
        self.assertEqual(self.status_state(), "syncing")

    def test_get_after_switch_returns_zeroed_summary(self) -> None:
        config.set_linked_guild(self.org, guild_id=OTHER)
        client = APIClient()
        client.force_authenticate(self.owner)
        response = client.get(
            f"/api/organizations/{self.org.pk}/discord-membership-sync/"
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(
            (
                body["state"],
                body["summary"],
                body["last_success_at"],
                body["last_attempt_at"],
            ),
            ("pending", default_summary(), None, None),
        )
