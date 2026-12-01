from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from app.models import CustomUser
from discordbot.models import (
    DiscordManagedCategory,
    DiscordManagedChannel,
    DiscordRoleRevocation,
    DiscordServerManagement,
)
from discordbot.permissions.flags import BIT
from discordbot.permissions.flags import PermissionFlag as F
from discordbot.server_management.constants import (
    DEFAULT_ADMIN_ALLOW,
    DEFAULT_STAFF_ALLOW,
    MANAGEABLE_OVERWRITE_MASK,
    SERVER_MANAGEMENT_BITS,
    SNOWFLAKE_RE,
    mask_to_names,
    names_to_mask,
)
from discordbot.server_management.plan import build_sync_plan
from events.models import Event, EventTeam
from league.models import League
from org.models import Organization
from tournament.models import Team, Tournament

GUILD = "100000000000000001"


class ConstantsTests(SimpleTestCase):
    def test_server_management_bits_value(self) -> None:
        self.assertEqual(68672 | SERVER_MANAGEMENT_BITS, 301010000)

    def test_mask_excludes_stream_vad_priority_admin(self) -> None:
        for flag in (F.STREAM, F.USE_VAD, F.PRIORITY_SPEAKER, F.ADMINISTRATOR):
            self.assertFalse(MANAGEABLE_OVERWRITE_MASK & BIT[flag], flag)

    def test_mask_includes_text_chat_bits(self) -> None:
        for flag in (F.SEND_MESSAGES, F.READ_MESSAGE_HISTORY):
            self.assertTrue(MANAGEABLE_OVERWRITE_MASK & BIT[flag], flag)

    def test_names_to_mask_rejects_outside_mask(self) -> None:
        with self.assertRaises(ValueError):
            names_to_mask(["ADMINISTRATOR"])

    def test_names_to_mask_rejects_unknown_name(self) -> None:
        with self.assertRaises(ValueError):
            names_to_mask(["NOT_A_FLAG"])

    def test_names_round_trip_in_flag_order(self) -> None:
        names = mask_to_names(DEFAULT_ADMIN_ALLOW)
        self.assertEqual(names_to_mask(reversed(names)), DEFAULT_ADMIN_ALLOW)
        self.assertEqual(
            names,
            [
                "MANAGE_CHANNELS",
                "VIEW_CHANNEL",
                "CONNECT",
                "SPEAK",
                "MUTE_MEMBERS",
                "DEAFEN_MEMBERS",
                "MOVE_MEMBERS",
                "MANAGE_ROLES",
            ],
        )

    def test_staff_default_lacks_manage_bits(self) -> None:
        self.assertFalse(DEFAULT_STAFF_ALLOW & BIT[F.MANAGE_CHANNELS])
        self.assertFalse(DEFAULT_STAFF_ALLOW & BIT[F.MANAGE_ROLES])
        self.assertEqual(DEFAULT_STAFF_ALLOW & ~DEFAULT_ADMIN_ALLOW, 0)
        self.assertEqual(len(mask_to_names(DEFAULT_STAFF_ALLOW)), 6)

    def test_snowflake_pattern(self) -> None:
        self.assertTrue(SNOWFLAKE_RE.fullmatch(GUILD))
        self.assertFalse(SNOWFLAKE_RE.fullmatch("1234"))
        self.assertFalse(SNOWFLAKE_RE.fullmatch("12345678901234567x"))


class ServerManagementModelFixture:
    def setUp(self) -> None:
        self.org = Organization.objects.create(name="DSM Org", discord_server_id=GUILD)
        self.management = DiscordServerManagement.objects.create(organization=self.org)
        self.category = DiscordManagedCategory.objects.create(
            management=self.management,
            guild_id=GUILD,
            channel_id="200000000000000001",
            name="Tournament Category",
            origin=DiscordManagedCategory.Origin.CREATED,
        )
        self.league = League.objects.create(
            organization=self.org, name="DSM League", steam_league_id=93001
        )
        self.tournament = Tournament.objects.create(
            name="DSM Cup", date_played=timezone.now(), league=self.league
        )
        self.team = Team.objects.create(tournament=self.tournament, name="Team 1")
        self.event = Event.objects.create(
            organization=self.org,
            name="DSM Event",
            scheduled_at=timezone.now() + timedelta(days=1),
        )
        self.captain = CustomUser.objects.create_user(
            username="dsm_captain", password="test"
        )
        self.event_team = EventTeam.objects.create(
            event=self.event, name="Team 1", captain=self.captain
        )
        self._next_channel = 300000000000000000

    def channel(self, **fields: object) -> DiscordManagedChannel:
        self._next_channel += 1
        values: dict[str, object] = {
            "management": self.management,
            "category": self.category,
            "guild_id": GUILD,
            "channel_id": str(self._next_channel),
            "parent_id": self.category.channel_id,
            "kind": DiscordManagedChannel.Kind.TEAM_VOICE,
            "name": "Team 1 Voice",
            "user_limit": 5,
            "state": DiscordManagedChannel.State.ACTIVE,
        }
        values.update(fields)
        return DiscordManagedChannel.objects.create(**values)

    def reload(self, record: DiscordManagedChannel) -> DiscordManagedChannel:
        return DiscordManagedChannel.objects.get(pk=record.pk)


class ServerManagementModelTests(ServerManagementModelFixture, TestCase):
    def test_defaults(self) -> None:
        row = DiscordServerManagement.objects.get(pk=self.management.pk)
        self.assertEqual(row.admin_role_name, "DF Admin")
        self.assertEqual(row.staff_role_name, "DF Staff")
        self.assertEqual(row.admin_allow(), DEFAULT_ADMIN_ALLOW)
        self.assertEqual(row.staff_allow(), DEFAULT_STAFF_ALLOW)
        self.assertEqual(row.state, DiscordServerManagement.State.DISABLED)
        self.assertEqual(row.sync_state, DiscordServerManagement.SyncState.IDLE)
        self.assertEqual(row.sync_generation, 0)
        self.assertEqual(self.org.discord_management, row)
        self.assertEqual(int(self.category.authorized_mask), MANAGEABLE_OVERWRITE_MASK)
        self.assertEqual(self.category.state, DiscordManagedCategory.State.ACTIVE)
        self.assertEqual(self.category.excluded_channel_ids, [])

    def test_is_verified_fresh(self) -> None:
        row = self.management
        self.assertFalse(row.is_verified_fresh(GUILD))
        row.guild_id = GUILD
        row.verified_at = timezone.now()
        self.assertTrue(row.is_verified_fresh(GUILD))
        self.assertFalse(row.is_verified_fresh("100000000000000002"))
        self.assertFalse(row.is_verified_fresh(None))
        row.verified_at = None
        self.assertFalse(row.is_verified_fresh(GUILD))

    def test_one_live_channel_per_team(self) -> None:
        self.channel(team=self.team, tournament=self.tournament)
        self.channel(
            team=self.team,
            tournament=self.tournament,
            state=DiscordManagedChannel.State.DELETED,
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.channel(team=self.team, tournament=self.tournament)

    def test_one_live_channel_per_event_team(self) -> None:
        self.channel(event_team=self.event_team, event=self.event)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.channel(
                event_team=self.event_team,
                event=self.event,
                state=DiscordManagedChannel.State.CREATING,
                channel_id=None,
            )

    def test_team_voice_requires_exactly_one_team(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.channel(
                team=self.team,
                event_team=self.event_team,
                tournament=self.tournament,
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.channel(tournament=self.tournament)

    def test_lobby_needs_no_team(self) -> None:
        lobby = self.channel(
            kind=DiscordManagedChannel.Kind.LOBBY_VOICE,
            tournament=self.tournament,
            name="Lobby",
        )
        self.assertIsNone(lobby.team_id)

    def test_live_record_needs_owner(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.channel(kind=DiscordManagedChannel.Kind.LOBBY_VOICE)

    def test_channel_id_unique_per_guild(self) -> None:
        first = self.channel(team=self.team, tournament=self.tournament)
        self.channel(
            channel_id=None,
            state=DiscordManagedChannel.State.CREATING,
            event_team=self.event_team,
            event=self.event,
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.channel(
                channel_id=first.channel_id,
                kind=DiscordManagedChannel.Kind.LOBBY_VOICE,
                tournament=self.tournament,
            )

    def test_category_unique_per_guild(self) -> None:
        other_org = Organization.objects.create(name="DSM Other")
        other = DiscordServerManagement.objects.create(organization=other_org)
        with self.assertRaises(IntegrityError), transaction.atomic():
            DiscordManagedCategory.objects.create(
                management=other,
                guild_id=GUILD,
                channel_id=self.category.channel_id,
                origin=DiscordManagedCategory.Origin.ADOPTED,
            )

    def test_org_delete_keeps_channel_records(self) -> None:
        tournament_record = self.channel(team=self.team, tournament=self.tournament)
        event_record = self.channel(event_team=self.event_team, event=self.event)

        self.org.delete()

        tournament_record = self.reload(tournament_record)
        self.assertIsNone(tournament_record.management_id)
        self.assertIsNone(tournament_record.category_id)
        self.assertEqual(tournament_record.guild_id, GUILD)
        self.assertEqual(tournament_record.tournament_id, self.tournament.pk)
        self.assertEqual(
            tournament_record.state, DiscordManagedChannel.State.PENDING_DELETE
        )
        event_record = self.reload(event_record)
        self.assertIsNone(event_record.management_id)
        self.assertEqual(event_record.guild_id, GUILD)
        self.assertEqual(event_record.state, DiscordManagedChannel.State.PENDING_DELETE)
        self.assertFalse(DiscordServerManagement.objects.exists())
        self.assertFalse(DiscordManagedCategory.objects.exists())

    def test_revocation_has_no_org_fk(self) -> None:
        revocation = DiscordRoleRevocation.objects.create(
            org_id=self.org.pk,
            guild_id=GUILD,
            role_id="400000000000000001",
            origin=DiscordRoleRevocation.Origin.CREATED,
            category_ids=[self.category.channel_id],
            delete_role=True,
            reason=DiscordRoleRevocation.Reason.RESET,
        )
        self.org.delete()
        revocation.refresh_from_db()
        self.assertEqual(revocation.state, DiscordRoleRevocation.State.PENDING)
        self.assertEqual(revocation.attempts, 0)
        self.assertEqual(revocation.last_error, {})


class RoleBindingInvariantTests(TestCase):
    def setUp(self) -> None:
        self.first = DiscordServerManagement.objects.create(
            organization=Organization.objects.create(name="Role Org 1"),
            guild_id=GUILD,
            admin_role_id="400000000000000101",
            staff_role_id="400000000000000102",
        )
        self.second_org = Organization.objects.create(name="Role Org 2")

    def test_same_slot_role_cannot_bind_twice(self) -> None:
        for field, role in (
            ("admin_role_id", "400000000000000101"),
            ("staff_role_id", "400000000000000102"),
        ):
            with self.subTest(field=field):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    DiscordServerManagement.objects.create(
                        organization=self.second_org, **{field: role}
                    )

    def test_one_row_cannot_bind_role_to_both_slots(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            DiscordServerManagement.objects.create(
                organization=self.second_org,
                admin_role_id="400000000000000103",
                staff_role_id="400000000000000103",
            )

    def test_cross_slot_conflict_rejected_by_validation_and_plan(self) -> None:
        second = DiscordServerManagement(
            organization=self.second_org,
            state=DiscordServerManagement.State.ENABLED,
            guild_id=GUILD,
            verified_at=timezone.now(),
            staff_role_id=self.first.admin_role_id,
        )
        with self.assertRaises(ValidationError):
            second.full_clean()
        with self.assertRaises(ValidationError):
            second.save()
        second.staff_role_id = None
        second.save()
        DiscordServerManagement.objects.filter(pk=second.pk).update(
            staff_role_id=self.first.admin_role_id
        )
        Organization.objects.filter(pk=self.second_org.pk).update(
            discord_server_id=GUILD
        )
        self.assertFalse(build_sync_plan(self.second_org.pk).available)
