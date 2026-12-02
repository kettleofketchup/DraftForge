from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from discordbot.models import (
    DiscordManagedCategory,
    DiscordManagedChannel,
    DiscordRoleRevocation,
    DiscordServerManagement,
)
from discordbot.server_management.lifecycle import (
    cancel_own_revocation,
    enqueue_role_revocation,
    revoke_for_org_deletion,
    switch_management_guild,
)
from league.models import League
from org.models import Organization, OrgLog
from tournament.models import Team, Tournament

OLD_GUILD = "100000000000000001"
NEW_GUILD = "100000000000000002"
ADMIN_ROLE = "400000000000000001"
STAFF_ROLE = "400000000000000002"
CATEGORY = "200000000000000001"
REMOVING_CATEGORY = "200000000000000002"
MISSING_CATEGORY = "200000000000000003"

State = DiscordManagedChannel.State


class LifecycleTests(TestCase):
    def setUp(self) -> None:
        self.org = Organization.objects.create(
            name="Lifecycle Org", discord_server_id=OLD_GUILD
        )
        self.actor = CustomUser.objects.create_user(
            username="lifecycle_admin", password="x"
        )
        self.management = DiscordServerManagement.objects.create(
            organization=self.org,
            state=DiscordServerManagement.State.ENABLED,
            guild_id=OLD_GUILD,
            verified_at=timezone.now(),
            verified_by=self.actor,
            admin_role_id=ADMIN_ROLE,
            admin_role_origin=DiscordServerManagement.Origin.CREATED,
            staff_role_id=STAFF_ROLE,
            staff_role_origin=DiscordServerManagement.Origin.ADOPTED,
            staff_role_missing=True,
            sync_generation=3,
        )
        self.category = self._category(CATEGORY, DiscordManagedCategory.State.ACTIVE)
        self._category(REMOVING_CATEGORY, DiscordManagedCategory.State.REMOVING)
        self._category(MISSING_CATEGORY, DiscordManagedCategory.State.MISSING)
        league = League.objects.create(
            organization=self.org, name="Lifecycle League", steam_league_id=93101
        )
        self.tournament = Tournament.objects.create(
            name="Lifecycle Cup", date_played=timezone.now(), league=league
        )
        self.team = Team.objects.create(tournament=self.tournament, name="Team 1")
        self._next_channel = 300000000000000000

    def _category(self, channel_id: str, state: str) -> DiscordManagedCategory:
        return DiscordManagedCategory.objects.create(
            management=self.management,
            guild_id=OLD_GUILD,
            channel_id=channel_id,
            state=state,
            name="Tournament Category",
            origin=DiscordManagedCategory.Origin.CREATED,
        )

    def _channel(self, **fields: object) -> DiscordManagedChannel:
        self._next_channel += 1
        values: dict[str, object] = {
            "management": self.management,
            "category": self.category,
            "guild_id": OLD_GUILD,
            "channel_id": str(self._next_channel),
            "parent_id": CATEGORY,
            "kind": DiscordManagedChannel.Kind.TEAM_VOICE,
            "name": "Team 1 Voice",
            "user_limit": 5,
            "state": State.ACTIVE,
            "tournament": self.tournament,
            "team": self.team,
        }
        values.update(fields)
        return DiscordManagedChannel.objects.create(**values)

    def _row(self) -> DiscordServerManagement:
        return DiscordServerManagement.objects.get(pk=self.management.pk)

    def _logs(self, action: str) -> list[OrgLog]:
        return list(
            OrgLog.objects.nocache().filter(organization=self.org, action=action)
        )

    def test_switch_writes_revocations_against_old_guild(self) -> None:
        ids = switch_management_guild(
            self.management, NEW_GUILD, reason="guild_switch", actor=self.actor
        )

        revocations = {
            r.role_id: r for r in DiscordRoleRevocation.objects.filter(pk__in=ids)
        }
        self.assertEqual(set(revocations), {ADMIN_ROLE, STAFF_ROLE})
        for revocation in revocations.values():
            self.assertEqual(revocation.guild_id, OLD_GUILD)
            self.assertEqual(revocation.org_id, self.org.pk)
            self.assertEqual(
                revocation.reason, DiscordRoleRevocation.Reason.GUILD_SWITCH
            )
            self.assertEqual(revocation.state, DiscordRoleRevocation.State.PENDING)
            self.assertEqual(
                sorted(revocation.category_ids), [CATEGORY, REMOVING_CATEGORY]
            )
        self.assertTrue(revocations[ADMIN_ROLE].delete_role)
        self.assertEqual(revocations[ADMIN_ROLE].origin, "created")
        self.assertFalse(revocations[STAFF_ROLE].delete_role)
        self.assertEqual(revocations[STAFF_ROLE].origin, "adopted")

    def test_switch_clears_roles_and_categories_then_binds_new(self) -> None:
        ids = switch_management_guild(
            self.management, NEW_GUILD, reason="guild_switch", actor=self.actor
        )

        row = self._row()
        self.assertEqual(row.guild_id, NEW_GUILD)
        self.assertEqual(row.state, DiscordServerManagement.State.DISABLED)
        self.assertEqual(row.sync_generation, 4)
        self.assertIsNone(row.verified_at)
        self.assertIsNone(row.verified_by_id)
        for field in ("admin_role_id", "staff_role_id"):
            self.assertIsNone(getattr(row, field))
        for field in ("admin_role_origin", "staff_role_origin"):
            self.assertIsNone(getattr(row, field))
        self.assertFalse(row.admin_role_missing)
        self.assertFalse(row.staff_role_missing)
        self.assertEqual(row.admin_role_name, "DF Admin")
        self.assertFalse(DiscordManagedCategory.objects.exists())
        self.assertEqual(self.management.guild_id, NEW_GUILD)

        [entry] = self._logs("discord_management_guild_switch")
        self.assertEqual(entry.actor, self.actor)
        self.assertEqual(entry.details["old_guild_id"], OLD_GUILD)
        self.assertEqual(entry.details["new_guild_id"], NEW_GUILD)
        self.assertEqual(sorted(entry.details["revocation_ids"]), sorted(ids))
        self.assertEqual(self._logs("discord_management_reset"), [])

    def test_switch_moves_live_channel_records_to_pending_delete(self) -> None:
        live = self._channel()
        creating = self._channel(
            kind=DiscordManagedChannel.Kind.LOBBY_VOICE,
            team=None,
            channel_id=None,
            state=State.CREATING,
        )
        later = timezone.now() + timedelta(hours=6)
        pending = self._channel(
            kind=DiscordManagedChannel.Kind.LOBBY_VOICE,
            team=None,
            state=State.PENDING_DELETE,
            delete_after=later,
        )
        deleted = self._channel(
            kind=DiscordManagedChannel.Kind.LOBBY_VOICE, team=None, state=State.DELETED
        )
        abandoned = self._channel(
            kind=DiscordManagedChannel.Kind.LOBBY_VOICE,
            team=None,
            state=State.ABANDONED,
        )
        before = timezone.now()

        switch_management_guild(
            self.management, NEW_GUILD, reason="guild_switch", actor=None
        )

        for record in (live, creating, pending):
            record.refresh_from_db()
            self.assertEqual(record.state, State.PENDING_DELETE)
            self.assertEqual(record.guild_id, OLD_GUILD)
            self.assertIsNotNone(record.delete_after)
            self.assertGreaterEqual(record.delete_after, before)
            self.assertLess(record.delete_after, later)
            self.assertEqual(record.management_id, self.management.pk)
            self.assertIsNone(record.category_id)
        deleted.refresh_from_db()
        abandoned.refresh_from_db()
        self.assertEqual(deleted.state, State.DELETED)
        self.assertEqual(abandoned.state, State.ABANDONED)

        fresh = self._channel(
            guild_id=NEW_GUILD,
            category=None,
            parent_id="200000000000000009",
            channel_id=str(self._next_channel + 100),
        )
        self.assertEqual(fresh.state, State.ACTIVE)

    def test_reset_sets_guild_none_and_logs_reset(self) -> None:
        ids = switch_management_guild(
            self.management, None, reason="reset", actor=self.actor
        )

        row = self._row()
        self.assertIsNone(row.guild_id)
        self.assertEqual(row.state, DiscordServerManagement.State.DISABLED)
        self.assertEqual(len(ids), 2)
        self.assertEqual(
            set(
                DiscordRoleRevocation.objects.filter(pk__in=ids).values_list(
                    "reason", flat=True
                )
            ),
            {DiscordRoleRevocation.Reason.RESET},
        )
        [entry] = self._logs("discord_management_reset")
        self.assertEqual(entry.actor, self.actor)
        self.assertEqual(entry.details["old_guild_id"], OLD_GUILD)
        self.assertIsNone(entry.details["new_guild_id"])
        self.assertEqual(self._logs("discord_management_guild_switch"), [])

    def test_switch_of_unbound_row_writes_no_revocations(self) -> None:
        DiscordServerManagement.objects.filter(pk=self.management.pk).update(
            guild_id=None
        )
        self.management.refresh_from_db()

        ids = switch_management_guild(
            self.management, None, reason="reset", actor=self.actor
        )

        self.assertEqual(ids, [])
        self.assertFalse(DiscordRoleRevocation.objects.exists())
        self.assertIsNone(self._row().admin_role_id)

    def test_org_delete_writes_revocations_and_keeps_records(self) -> None:
        tournament_record = self._channel()
        lobby = self._channel(kind=DiscordManagedChannel.Kind.LOBBY_VOICE, team=None)
        org_pk = self.org.pk
        before = timezone.now()

        self.org.delete()

        revocations = list(DiscordRoleRevocation.objects.all())
        self.assertEqual({r.role_id for r in revocations}, {ADMIN_ROLE, STAFF_ROLE})
        for revocation in revocations:
            self.assertEqual(
                revocation.reason, DiscordRoleRevocation.Reason.ORG_DELETED
            )
            self.assertEqual(revocation.guild_id, OLD_GUILD)
            self.assertEqual(revocation.org_id, org_pk)
        self.assertEqual(
            {r.role_id for r in revocations if r.delete_role}, {ADMIN_ROLE}
        )
        for record in (tournament_record, lobby):
            record.refresh_from_db()
            self.assertEqual(record.state, State.PENDING_DELETE)
            self.assertGreaterEqual(record.delete_after, before)
            self.assertEqual(record.guild_id, OLD_GUILD)
            self.assertIsNone(record.management_id)
        self.assertFalse(DiscordServerManagement.objects.exists())

    def test_revoke_for_org_deletion_without_row(self) -> None:
        bare = Organization.objects.create(name="Bare Org")
        self.assertEqual(revoke_for_org_deletion(bare.pk), [])
        bare.delete()
        self.assertFalse(DiscordRoleRevocation.objects.exists())

    def test_cancel_own_revocation(self) -> None:
        own = enqueue_role_revocation(
            self.management, "admin", DiscordRoleRevocation.Reason.ROLE_REPLACED
        )
        assert own is not None
        other_org = Organization.objects.create(name="Other Org")
        foreign = DiscordRoleRevocation.objects.create(
            org_id=other_org.pk,
            guild_id=OLD_GUILD,
            role_id=STAFF_ROLE,
            origin=DiscordRoleRevocation.Origin.CREATED,
            reason=DiscordRoleRevocation.Reason.RESET,
        )
        done = DiscordRoleRevocation.objects.create(
            org_id=self.org.pk,
            guild_id=OLD_GUILD,
            role_id="400000000000000003",
            origin=DiscordRoleRevocation.Origin.CREATED,
            reason=DiscordRoleRevocation.Reason.RESET,
            state=DiscordRoleRevocation.State.DONE,
        )

        self.assertTrue(cancel_own_revocation(self.management, ADMIN_ROLE))
        self.assertFalse(DiscordRoleRevocation.objects.filter(pk=own.pk).exists())
        self.assertFalse(cancel_own_revocation(self.management, ADMIN_ROLE))
        self.assertFalse(cancel_own_revocation(self.management, STAFF_ROLE))
        self.assertTrue(DiscordRoleRevocation.objects.filter(pk=foreign.pk).exists())
        self.assertFalse(cancel_own_revocation(self.management, "400000000000000003"))
        self.assertTrue(DiscordRoleRevocation.objects.filter(pk=done.pk).exists())

    def test_cancel_own_blocked_revocation(self) -> None:
        blocked = enqueue_role_revocation(
            self.management, "staff", DiscordRoleRevocation.Reason.ROLE_REPLACED
        )
        assert blocked is not None
        DiscordRoleRevocation.objects.filter(pk=blocked.pk).update(
            state=DiscordRoleRevocation.State.BLOCKED
        )
        self.assertTrue(cancel_own_revocation(self.management, STAFF_ROLE))

    def test_no_revocation_for_unset_role(self) -> None:
        DiscordServerManagement.objects.filter(pk=self.management.pk).update(
            staff_role_id=None, staff_role_origin=None
        )
        self.management.refresh_from_db()

        self.assertIsNone(
            enqueue_role_revocation(
                self.management, "staff", DiscordRoleRevocation.Reason.ROLE_REPLACED
            )
        )
        ids = switch_management_guild(
            self.management, NEW_GUILD, reason="guild_switch", actor=None
        )
        self.assertEqual(
            list(
                DiscordRoleRevocation.objects.filter(pk__in=ids).values_list(
                    "role_id", flat=True
                )
            ),
            [ADMIN_ROLE],
        )


PUBLISH = "discordbot.server_management.hooks.publish_task"


class RevocationDispatchTests(LifecycleTests):
    def _published(self, publish: mock.MagicMock) -> list[int]:
        return sorted(call.args[1][0] for call in publish.call_args_list)

    def test_switch_and_reset_dispatch_after_commit(self) -> None:
        with mock.patch(PUBLISH) as publish:
            with self.captureOnCommitCallbacks(execute=False) as callbacks:
                ids = switch_management_guild(
                    self.management, None, reason="reset", actor=self.actor
                )
            publish.assert_not_called()
            for callback in callbacks:
                callback()
        self.assertEqual(self._published(publish), sorted(ids))
        self.assertEqual(len(ids), 2)

    def test_org_delete_dispatches_after_commit(self) -> None:
        with mock.patch(PUBLISH) as publish:
            with self.captureOnCommitCallbacks(execute=True):
                self.org.delete()
        revocations = DiscordRoleRevocation.objects.filter(
            reason=DiscordRoleRevocation.Reason.ORG_DELETED
        ).values_list("pk", flat=True)
        self.assertEqual(self._published(publish), sorted(revocations))

    def test_server_edit_dispatches_after_commit(self) -> None:
        with mock.patch(PUBLISH) as publish:
            with self.captureOnCommitCallbacks(execute=True):
                self.org.discord_server_id = NEW_GUILD
                self.org.save(update_fields=["discord_server_id"])
        revocations = DiscordRoleRevocation.objects.filter(
            reason=DiscordRoleRevocation.Reason.GUILD_SWITCH
        ).values_list("pk", flat=True)
        self.assertEqual(len(revocations), 2)
        self.assertEqual(self._published(publish), sorted(revocations))
