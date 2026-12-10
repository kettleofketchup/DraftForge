from datetime import timedelta

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from social_django.models import UserSocialAuth

from app.models import CustomUser
from discordbot.models import (
    DiscordManagedCategory,
    DiscordManagedChannel,
    DiscordServerManagement,
)
from discordbot.server_management import channels_service
from discordbot.server_management.constants import scope_job_key
from discordbot.server_management.internal_schemas_channels import RecordUpdate
from events.models import Event, EventTeam
from league.models import League
from org.models import Organization
from tournament.models import Team, Tournament

GUILD = "100000000000000061"
CATEGORY = "200000000000000061"
LOBBY = "300000000000000069"
LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "test_dsm_channels_service",
    }
}

State = DiscordManagedChannel.State
Kind = DiscordManagedChannel.Kind


class ChannelServiceFixture:
    def setUp(self) -> None:
        cache.clear()
        self.org = Organization.objects.create(
            name="Channel Org", discord_server_id=GUILD
        )
        self.management = DiscordServerManagement.objects.create(
            organization=self.org,
            state=DiscordServerManagement.State.ENABLED,
            guild_id=GUILD,
            verified_at=timezone.now(),
            admin_role_id="400000000000000061",
            staff_role_id="400000000000000062",
        )
        self.category = DiscordManagedCategory.objects.create(
            management=self.management,
            guild_id=GUILD,
            channel_id=CATEGORY,
            name="Tournament Category",
            origin=DiscordManagedCategory.Origin.ADOPTED,
        )
        self.league = League.objects.create(
            organization=self.org, name="Channel League", steam_league_id=93061
        )
        self.tournament = Tournament.objects.create(
            name="Channel Cup",
            date_played=timezone.now() + timedelta(hours=1),
            league=self.league,
            people_per_team=5,
        )
        self.team_a = Team.objects.create(tournament=self.tournament, name="Team A")
        self.team_b = Team.objects.create(tournament=self.tournament, name="Team B")
        self.scope: channels_service.Scope = ("tournament", self.tournament.pk)

    def claim(self, **kw: bool) -> channels_service.ClaimResult:
        return channels_service.claim_team_channels(
            self.scope, self.category, create_lobby=kw.get("create_lobby", False)
        )


@override_settings(CACHES=LOCMEM)
class ClaimTests(ChannelServiceFixture, TestCase):
    def test_plan_excludes_records_bound_to_different_management(self) -> None:
        other = Organization.objects.create(
            name="Other scope org", discord_server_id=GUILD
        )
        other_management = DiscordServerManagement.objects.create(organization=other)
        record = DiscordManagedChannel.objects.create(
            management=other_management,
            guild_id=GUILD,
            parent_id=CATEGORY,
            tournament=self.tournament,
            team=self.team_a,
            kind=Kind.TEAM_VOICE,
            name="Foreign",
            state=State.ACTIVE,
        )
        plan = channels_service.channel_plan(self.scope)
        self.assertNotIn(record.pk, [r.id for r in plan.records])

    def test_claims_under_partial_unique(self) -> None:
        first = self.claim()
        self.assertEqual(len(first.claimed), 2)
        self.assertEqual(first.exists, [])
        second = self.claim()
        self.assertEqual(second.claimed, [])
        self.assertEqual(sorted(second.exists), [self.team_a.pk, self.team_b.pk])
        self.assertEqual(
            DiscordManagedChannel.objects.filter(state=State.CREATING).count(), 2
        )
        row = DiscordManagedChannel.objects.get(team=self.team_a)
        self.assertEqual(row.user_limit, 5)
        self.assertEqual(row.parent_id, CATEGORY)
        self.assertIsNotNone(row.claimed_at)
        self.assertIsNotNone(row.delete_after)

    def test_lobby_claim_only_without_lobby(self) -> None:
        result = self.claim(create_lobby=True)
        lobby = DiscordManagedChannel.objects.get(pk=result.lobby_claim)
        self.assertEqual(lobby.kind, Kind.LOBBY_VOICE)
        self.assertEqual(lobby.name, "Channel Cup Lobby")
        self.assertEqual(lobby.user_limit, 0)
        self.assertIsNone(self.claim(create_lobby=True).lobby_claim)

    def test_event_with_tournament_resolves_to_tournament_scope(self) -> None:
        event = Event.objects.create(
            organization=self.org,
            name="Linked Event",
            scheduled_at=timezone.now(),
            tournament=self.tournament,
        )
        standalone = Event.objects.create(
            organization=self.org, name="Solo Event", scheduled_at=timezone.now()
        )
        self.assertEqual(
            channels_service.resolve_scope("event", event.pk),
            ("tournament", self.tournament.pk),
        )
        self.assertEqual(
            channels_service.resolve_scope("event", standalone.pk),
            ("event", standalone.pk),
        )
        with self.assertRaises(ValueError):
            channels_service.resolve_scope("league", 1)

    def test_team_size_clamped(self) -> None:
        for value, expected in ((0, 1), (-3, 1), (150, 99), (None, 5), (7, 7)):
            with self.subTest(value=value):
                self.assertEqual(channels_service.clamp_team_size(value), expected)
        Tournament.objects.filter(pk=self.tournament.pk).update(people_per_team=0)
        self.assertEqual(channels_service.team_size(self.scope), 1)
        Tournament.objects.filter(pk=self.tournament.pk).update(people_per_team=150)
        self.assertEqual(channels_service.team_size(self.scope), 99)
        event = Event.objects.create(
            organization=self.org,
            name="Solo Event",
            scheduled_at=timezone.now(),
            people_per_team=3,
        )
        self.assertEqual(channels_service.team_size(("event", event.pk)), 3)


@override_settings(CACHES=LOCMEM)
class DueAndRecordTests(ChannelServiceFixture, TestCase):
    def record(self, **fields: object) -> DiscordManagedChannel:
        values: dict[str, object] = {
            "management": self.management,
            "category": self.category,
            "guild_id": GUILD,
            "parent_id": CATEGORY,
            "kind": Kind.TEAM_VOICE,
            "name": "Team 1 Voice",
            "tournament": self.tournament,
            "state": State.ACTIVE,
            "delete_after": timezone.now() - timedelta(minutes=1),
        }
        values.update(fields)
        return DiscordManagedChannel.objects.create(**values)

    def test_due_cleanup_excludes_abandoned_attempts_and_in_progress(self) -> None:
        due = self.record(team=self.team_a, channel_id="300000000000000061")
        self.record(
            team=self.team_b, channel_id="300000000000000062", delete_attempts=12
        )
        self.record(
            channel_id="300000000000000063",
            kind=Kind.LOBBY_VOICE,
            state=State.ABANDONED,
        )
        self.record(
            channel_id="300000000000000064",
            kind=Kind.LOBBY_VOICE,
            delete_after=timezone.now() + timedelta(hours=1),
        )
        other = Tournament.objects.create(
            name="Live Cup",
            date_played=timezone.now(),
            league=self.league,
            state="in_progress",
        )
        self.record(
            tournament=other,
            team=Team.objects.create(tournament=other, name="Live"),
            channel_id="300000000000000065",
        )
        ids = [r.pk for r in channels_service.due_cleanup_records(timezone.now())]
        self.assertEqual(ids, [due.pk])

    def test_ownerless_pending_records_due(self) -> None:
        record = self.record(team=self.team_a, channel_id="300000000000000066")
        DiscordManagedChannel.objects.filter(pk=record.pk).update(
            state=State.PENDING_DELETE, tournament=None, team=None, management=None
        )
        ids = [r.pk for r in channels_service.due_cleanup_records(timezone.now())]
        self.assertEqual(ids, [record.pk])

    def test_stale_claims_are_due(self) -> None:
        stale = self.record(
            team=self.team_a,
            state=State.CREATING,
            claimed_at=timezone.now() - timedelta(minutes=20),
            delete_after=timezone.now() + timedelta(hours=5),
        )
        self.record(team=self.team_b, state=State.CREATING, claimed_at=timezone.now())
        ids = [r.pk for r in channels_service.due_cleanup_records(timezone.now())]
        self.assertEqual(ids, [stale.pk])

    def test_due_cleanup_skips_locked_scope_and_locks_listed(self) -> None:
        due = self.record(team=self.team_a, channel_id="300000000000000071")
        other = Tournament.objects.create(
            name="Busy Cup", date_played=timezone.now(), league=self.league
        )
        self.record(
            tournament=other,
            team=Team.objects.create(tournament=other, name="Busy"),
            channel_id="300000000000000072",
        )
        busy_key = scope_job_key("tournament", other.pk)
        cache.set(busy_key, "manual-job", 60)
        listing = channels_service.due_cleanup(timezone.now())
        self.assertEqual([r.id for r in listing.records], [due.pk])
        assert listing.lease_id is not None
        own_key = scope_job_key("tournament", self.tournament.pk)
        self.assertEqual(cache.get(own_key), listing.lease_id)
        channels_service.release_cleanup(listing.lease_id)
        self.assertIsNone(cache.get(own_key))
        self.assertEqual(cache.get(busy_key), "manual-job")

    def test_due_cleanup_lists_team_members_and_managed_categories(self) -> None:
        user = CustomUser.objects.create_user(
            username="due_member", password="x", discordId="500000000000000071"
        )
        UserSocialAuth.objects.create(
            user=user, provider="discord", uid="500000000000000071"
        )
        self.team_a.members.add(user)
        due = self.record(team=self.team_a, channel_id="300000000000000073")
        listing = channels_service.due_cleanup(timezone.now())
        self.assertEqual(
            [(m.user_pk, m.discord_id) for m in listing.members[due.pk]],
            [(user.pk, "500000000000000071")],
        )
        self.assertEqual(listing.managed_category_ids, {GUILD: [CATEGORY]})

    def test_plans_export_private_channel_exclusions(self) -> None:
        self.category.excluded_channel_ids = [LOBBY]
        self.category.save(update_fields=["excluded_channel_ids"])
        self.record(team=self.team_a, channel_id="300000000000000073")
        plan = channels_service.channel_plan(self.scope, CATEGORY)
        self.assertEqual(plan.excluded_channel_ids, [LOBBY])
        listing = channels_service.due_cleanup(timezone.now())
        self.assertEqual(listing.excluded_channel_ids, {GUILD: [LOBBY]})

    def test_lobby_record_delete_clears_category_lobby(self) -> None:
        lobby = self.record(kind=Kind.LOBBY_VOICE, state=State.CREATING)
        channels_service.record_update(
            [RecordUpdate(id=lobby.pk, state="active", channel_id=LOBBY)]
        )
        self.category.refresh_from_db()
        self.assertEqual(self.category.lobby_channel_id, LOBBY)
        channels_service.record_update([RecordUpdate(id=lobby.pk, state="deleted")])
        self.category.refresh_from_db()
        lobby.refresh_from_db()
        self.assertIsNone(self.category.lobby_channel_id)
        self.assertIsNotNone(lobby.deleted_at)

    def test_record_update_rejects_duplicate_channel_and_late_creating(self) -> None:
        first = self.record(team=self.team_a, channel_id="300000000000000067")
        second = self.record(team=self.team_b, state=State.CREATING)
        response = channels_service.record_update(
            [
                RecordUpdate(
                    id=second.pk, state="active", channel_id="300000000000000067"
                ),
                RecordUpdate(id=first.pk, state="creating", name="renamed"),
            ]
        )
        self.assertEqual(response.rejected, [second.pk, first.pk])
        first.refresh_from_db()
        self.assertEqual(first.state, State.ACTIVE)

    def test_plan_lists_teams_members_and_records(self) -> None:
        user = CustomUser.objects.create_user(
            username="plan_member", password="x", discordId="500000000000000061"
        )
        UserSocialAuth.objects.create(
            user=user, provider="discord", uid="500000000000000061"
        )
        self.team_a.members.add(user)
        record = self.record(team=self.team_a, channel_id="300000000000000068")
        plan = channels_service.channel_plan(self.scope, CATEGORY)
        self.assertTrue(plan.available)
        self.assertEqual(plan.guild_id, GUILD)
        self.assertEqual(plan.managed_category_ids, [CATEGORY])
        self.assertEqual(plan.recorded_channel_ids, ["300000000000000068"])
        team = next(t for t in plan.teams if t.team_pk == self.team_a.pk)
        self.assertEqual(team.record_id, record.pk)
        self.assertEqual(
            [(m.user_pk, m.discord_id) for m in team.members],
            [(user.pk, "500000000000000061")],
        )
        self.assertEqual(
            {r.role_id for r in plan.role_overwrites},
            {
                "400000000000000061",
                "400000000000000062",
            },
        )

    def test_plan_omits_discord_ids_without_matching_oauth_link(self) -> None:
        spoofed = CustomUser.objects.create_user(
            username="spoofed", password="x", discordId="500000000000000063"
        )
        stale = CustomUser.objects.create_user(
            username="stale_link", password="x", discordId="500000000000000064"
        )
        UserSocialAuth.objects.create(
            user=stale, provider="discord", uid="500000000000000065"
        )
        self.team_a.members.add(spoofed, stale)
        team = next(
            t
            for t in channels_service.channel_plan(self.scope).teams
            if t.team_pk == self.team_a.pk
        )
        self.assertEqual(
            {(m.user_pk, m.discord_id) for m in team.members},
            {(spoofed.pk, None), (stale.pk, None)},
        )

    def test_plan_unavailable_when_disabled_or_unknown_category(self) -> None:
        self.assertFalse(
            channels_service.channel_plan(self.scope, "999999999999999999").available
        )
        DiscordServerManagement.objects.filter(pk=self.management.pk).update(
            state=DiscordServerManagement.State.DISABLED
        )
        self.assertFalse(channels_service.channel_plan(self.scope).available)

    def test_event_team_plan(self) -> None:
        captain = CustomUser.objects.create_user(
            username="ev_captain", password="x", discordId="500000000000000062"
        )
        event = Event.objects.create(
            organization=self.org, name="Solo Event", scheduled_at=timezone.now()
        )
        team = EventTeam.objects.create(event=event, name="Event Team", captain=captain)
        plan = channels_service.channel_plan(("event", event.pk))
        self.assertEqual(plan.teams[0].event_team_pk, team.pk)
        self.assertEqual(plan.teams[0].members[0].user_pk, captain.pk)
