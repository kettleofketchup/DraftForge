from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from app.models import CustomUser
from discordbot.models import DiscordRoleRevocation, DiscordServerManagement
from org.discord_names import reset_org_guild_nicknames
from org.models import Organization, OrgLog, OrgUser

LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "test_discord_server_change",
    }
}
APPLY = "user.tasks.discord_name_sync.sync_org_discord_names.apply_async"
BOUND_GUILD = "100000000000000011"
NEW_GUILD = "100000000000000012"


@override_settings(CACHES=LOCMEM)
class DiscordServerChangeTest(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.org = Organization.objects.create(
            name="Switch Org", discord_server_id="111"
        )
        self.other = Organization.objects.create(
            name="Other Org", discord_server_id="111"
        )
        self.user = CustomUser.objects.create_user(username="sw_user", password="x")
        self.org_user = OrgUser.objects.create(
            user=self.user, organization=self.org, guild_nickname="DragonClaw"
        )
        self.other_ou = OrgUser.objects.create(
            user=self.user, organization=self.other, guild_nickname="Other"
        )

    def _nick(self, ou: OrgUser) -> str | None:
        return OrgUser.objects.nocache().get(pk=ou.pk).guild_nickname

    def _save(self, value: str | None) -> mock.MagicMock:
        with mock.patch(APPLY) as apply_async:
            with self.captureOnCommitCallbacks(execute=True):
                org = Organization.objects.nocache().get(pk=self.org.pk)
                org.discord_server_id = value
                org.save()
        return apply_async

    def test_switching_guild_blanks_and_enqueues(self) -> None:
        apply_async = self._save("222")
        self.assertIsNone(self._nick(self.org_user))
        self.assertEqual(self._nick(self.other_ou), "Other")
        apply_async.assert_called_once()
        self.assertEqual(apply_async.call_args.kwargs["args"], [self.org.pk])

    def test_clearing_blanks_without_enqueue(self) -> None:
        apply_async = self._save(None)
        self.assertIsNone(self._nick(self.org_user))
        apply_async.assert_not_called()

    def test_clearing_to_empty_string_blanks_without_enqueue(self) -> None:
        apply_async = self._save("")
        self.assertIsNone(self._nick(self.org_user))
        apply_async.assert_not_called()

    def test_same_value_does_nothing(self) -> None:
        apply_async = self._save("111")
        self.assertEqual(self._nick(self.org_user), "DragonClaw")
        apply_async.assert_not_called()

    def test_other_field_change_does_nothing(self) -> None:
        with mock.patch(APPLY) as apply_async:
            with self.captureOnCommitCallbacks(execute=True):
                org = Organization.objects.nocache().get(pk=self.org.pk)
                org.name = "Renamed"
                org.save()
        self.assertEqual(self._nick(self.org_user), "DragonClaw")
        apply_async.assert_not_called()

    def test_create_does_nothing(self) -> None:
        with mock.patch(APPLY) as apply_async:
            with self.captureOnCommitCallbacks(execute=True):
                Organization.objects.create(name="Fresh", discord_server_id="333")
        apply_async.assert_not_called()

    def test_reset_invalidates_org_users_and_users(self) -> None:
        with mock.patch("org.discord_names.invalidate_after_commit") as spy:
            count = reset_org_guild_nicknames(self.org, enqueue=False)
        self.assertEqual(count, 1)
        args = [a for call in spy.call_args_list for a in call.args]
        self.assertTrue(
            any(isinstance(a, OrgUser) and a.pk == self.org_user.pk for a in args)
        )
        self.assertTrue(
            any(isinstance(a, CustomUser) and a.pk == self.user.pk for a in args)
        )

    def test_reset_evicts_cached_org_user_read(self) -> None:
        OrgUser.objects.get(pk=self.org_user.pk)
        with self.captureOnCommitCallbacks(execute=True):
            reset_org_guild_nicknames(self.org, enqueue=False)
        self.assertIsNone(OrgUser.objects.get(pk=self.org_user.pk).guild_nickname)

    def test_reset_with_no_nicknames_returns_zero(self) -> None:
        empty = Organization.objects.create(name="Empty", discord_server_id="444")
        with mock.patch(APPLY) as apply_async:
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(reset_org_guild_nicknames(empty, enqueue=True), 0)
        apply_async.assert_called_once()


@override_settings(CACHES=LOCMEM)
class ServerIdManagementSwitchTest(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.org = Organization.objects.create(
            name="Bound Org", discord_server_id=BOUND_GUILD
        )
        self.management = DiscordServerManagement.objects.create(
            organization=self.org,
            state=DiscordServerManagement.State.ENABLED,
            guild_id=BOUND_GUILD,
            verified_at=timezone.now(),
            admin_role_id="400000000000000011",
            admin_role_origin=DiscordServerManagement.Origin.CREATED,
            staff_role_id="400000000000000012",
            staff_role_origin=DiscordServerManagement.Origin.ADOPTED,
        )

    def _save(self, value: str | None, org_pk: int | None = None) -> None:
        with mock.patch(APPLY), self.captureOnCommitCallbacks(execute=True):
            org = Organization.objects.nocache().get(pk=org_pk or self.org.pk)
            org.discord_server_id = value
            org.save()

    def _row(self, pk: int | None = None) -> DiscordServerManagement:
        return DiscordServerManagement.objects.get(pk=pk or self.management.pk)

    def _switch_logs(self) -> int:
        return (
            OrgLog.objects.nocache()
            .filter(organization=self.org, action="discord_management_guild_switch")
            .count()
        )

    def test_patching_server_id_does_not_verify(self) -> None:
        unbound_org = Organization.objects.create(name="Unbound Org")
        unbound = DiscordServerManagement.objects.create(organization=unbound_org)

        self._save(NEW_GUILD, org_pk=unbound_org.pk)

        row = self._row(unbound.pk)
        self.assertIsNone(row.guild_id)
        self.assertIsNone(row.verified_at)
        self.assertFalse(DiscordRoleRevocation.objects.exists())

    def test_patching_server_id_away_from_bound_guild_switches_once(self) -> None:
        self._save(NEW_GUILD)
        self._save(NEW_GUILD)

        self.assertEqual(self._switch_logs(), 1)
        revocations = DiscordRoleRevocation.objects.all()
        self.assertEqual(revocations.count(), 2)
        self.assertEqual(
            set(revocations.values_list("guild_id", flat=True)), {BOUND_GUILD}
        )
        row = self._row()
        self.assertIsNone(row.guild_id)
        self.assertIsNone(row.admin_role_id)
        self.assertEqual(row.state, DiscordServerManagement.State.DISABLED)

    def test_clearing_server_id_switches(self) -> None:
        self._save(None)
        self.assertEqual(self._switch_logs(), 1)
        self.assertIsNone(self._row().guild_id)

    def test_saving_same_server_id_does_not_switch(self) -> None:
        self._save(BOUND_GUILD)
        with mock.patch(APPLY), self.captureOnCommitCallbacks(execute=True):
            org = Organization.objects.nocache().get(pk=self.org.pk)
            org.name = "Renamed"
            org.save(update_fields=["name"])

        self.assertEqual(self._switch_logs(), 0)
        self.assertEqual(self._row().guild_id, BOUND_GUILD)
        self.assertFalse(DiscordRoleRevocation.objects.exists())

    def test_queryset_update_switches_like_save(self) -> None:
        with mock.patch(APPLY), self.captureOnCommitCallbacks(execute=True):
            Organization.objects.filter(pk=self.org.pk).update(
                discord_server_id=NEW_GUILD
            )

        row = self._row()
        self.assertIsNone(row.guild_id)
        self.assertIsNone(row.admin_role_id)
        self.assertFalse(row.is_verified_fresh(NEW_GUILD))
        self.assertEqual(self._switch_logs(), 1)
