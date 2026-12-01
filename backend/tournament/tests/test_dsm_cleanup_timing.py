from datetime import datetime, timedelta

from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from discordbot.models import DiscordManagedChannel
from events.completion import close_event
from events.constants import EventState
from events.event_lifecycle import cancel_event
from events.models import Event, EventTeam
from events.reopen import reopen_event
from league.models import League
from org.models import Organization
from tournament.models import Team, Tournament
from tournament.serializers.tournament import TournamentSerializer

GUILD = "100000000000000101"
CATEGORY = "200000000000000101"
TOLERANCE = timedelta(seconds=30)


class CleanupTimingTests(TestCase):
    def setUp(self) -> None:
        self.org = Organization.objects.create(name="Timing Org")
        league = League.objects.create(
            organization=self.org, name="Timing League", steam_league_id=93101
        )
        self.date_played = timezone.now() + timedelta(days=2)
        self.tournament = Tournament.objects.create(
            name="Timing Cup",
            date_played=self.date_played,
            league=league,
            state="in_progress",
        )
        self.team = Team.objects.create(tournament=self.tournament, name="Team 1")
        self.ends_at = timezone.now() + timedelta(hours=3)
        self.event = Event.objects.create(
            organization=self.org,
            name="Timing Event",
            scheduled_at=timezone.now() + timedelta(hours=1),
            ends_at=self.ends_at,
            state=EventState.IN_PROGRESS,
        )
        captain = CustomUser.objects.create_user(username="timing_cap", password="x")
        self.event_team = EventTeam.objects.create(
            event=self.event, name="Team 1", captain=captain
        )

    def record(self, **fields: object) -> DiscordManagedChannel:
        values: dict[str, object] = {
            "guild_id": GUILD,
            "parent_id": CATEGORY,
            "kind": DiscordManagedChannel.Kind.TEAM_VOICE,
            "name": "Team 1",
            "state": DiscordManagedChannel.State.ACTIVE,
            "delete_after": timezone.now() + timedelta(days=9),
        }
        values.update(fields)
        return DiscordManagedChannel.objects.create(**values)

    def assertNear(self, value: datetime | None, expected: datetime) -> None:
        assert value is not None
        self.assertLess(abs(value - expected), TOLERANCE)

    def test_event_ends_at_plus_six_hours(self) -> None:
        record = self.record(event=self.event, event_team=self.event_team)
        new_end = timezone.now() + timedelta(hours=10)
        self.event.ends_at = new_end
        self.event.save()
        record.refresh_from_db()
        self.assertNear(record.delete_after, new_end + timedelta(hours=6))

    def test_event_save_without_timing_change_keeps_deadline(self) -> None:
        record = self.record(event=self.event, event_team=self.event_team)
        before = record.delete_after
        self.event.name = "Renamed"
        self.event.save()
        record.refresh_from_db()
        self.assertEqual(record.delete_after, before)

    def test_close_caps_at_now_plus_two_hours(self) -> None:
        record = self.record(event=self.event, event_team=self.event_team)
        earlier = self.record(
            event=self.event,
            kind=DiscordManagedChannel.Kind.LOBBY_VOICE,
            delete_after=timezone.now() + timedelta(minutes=30),
        )
        close_event(self.event, new_state=EventState.COMPLETED, source="auto")
        record.refresh_from_db()
        earlier.refresh_from_db()
        self.assertNear(record.delete_after, timezone.now() + timedelta(hours=2))
        self.assertNear(earlier.delete_after, timezone.now() + timedelta(minutes=30))

    def test_cancel_without_tournament_caps_at_now_plus_two_hours(self) -> None:
        Event.objects.filter(pk=self.event.pk).update(state=EventState.SIGNUPS_OPEN)
        self.event.refresh_from_db()
        record = self.record(event=self.event, event_team=self.event_team)
        cancel_event(self.event, actor=None)
        record.refresh_from_db()
        self.assertNear(record.delete_after, timezone.now() + timedelta(hours=2))

    def test_event_reopen_recomputes_deadline(self) -> None:
        record = self.record(event=self.event, event_team=self.event_team)
        close_event(self.event, new_state=EventState.COMPLETED, source="auto")
        self.event.refresh_from_db()
        reopen_event(self.event, actor=None)
        record.refresh_from_db()
        self.assertNear(record.delete_after, self.ends_at + timedelta(hours=6))

    def test_tournament_past_via_serializer_sets_now_plus_six_hours(self) -> None:
        record = self.record(tournament=self.tournament, team=self.team)
        serializer = TournamentSerializer(
            self.tournament, data={"state": "past"}, partial=True
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        record.refresh_from_db()
        self.assertNear(record.delete_after, timezone.now() + timedelta(hours=6))

    def test_reopen_restores_fallback(self) -> None:
        record = self.record(tournament=self.tournament, team=self.team)
        self.tournament.state = "past"
        self.tournament.save(update_fields=["state"])
        self.tournament.state = "in_progress"
        self.tournament.save(update_fields=["state"])
        record.refresh_from_db()
        self.assertNear(record.delete_after, self.date_played + timedelta(hours=24))

    def test_unrelated_tournament_save_keeps_deadline(self) -> None:
        record = self.record(tournament=self.tournament, team=self.team)
        before = record.delete_after
        fresh = Tournament.objects.only("pk", "name").get(pk=self.tournament.pk)
        fresh.name = "Renamed"
        fresh.save(update_fields=["name"])
        record.refresh_from_db()
        self.assertEqual(record.delete_after, before)


class PendingCleanupTimingTests(CleanupTimingTests):
    def test_event_reopen_reschedules_occupied_cleanup(self) -> None:
        record = self.record(
            event=self.event,
            event_team=self.event_team,
            state="pending_delete",
            delete_after=timezone.now(),
            last_error={"code": "occupied"},
        )
        close_event(self.event, new_state=EventState.COMPLETED, source="auto")
        self.event.refresh_from_db()
        reopen_event(self.event, actor=None)
        record.refresh_from_db()
        self.assertNear(record.delete_after, self.ends_at + timedelta(hours=6))

    def test_tournament_reopen_reschedules_occupied_cleanup(self) -> None:
        record = self.record(
            tournament=self.tournament,
            team=self.team,
            state="pending_delete",
            delete_after=timezone.now(),
            last_error={"code": "occupied"},
        )
        self.tournament.state = "past"
        self.tournament.save(update_fields=["state"])
        self.tournament.state = "open"
        self.tournament.save(update_fields=["state"])
        record.refresh_from_db()
        self.assertNear(record.delete_after, self.date_played + timedelta(hours=24))

    def test_future_event_reschedule_preserves_manual_delete_intent(self) -> None:
        record = self.record(
            event=self.event,
            event_team=self.event_team,
            state="pending_delete",
            delete_after=timezone.now(),
            last_error={"code": "occupied", "delete_intent": "manual"},
        )
        before = record.delete_after
        self.event.ends_at = self.ends_at + timedelta(days=1)
        self.event.save(update_fields=["ends_at"])
        record.refresh_from_db()
        self.assertEqual(record.delete_after, before)

    def test_future_event_reschedule_updates_occupied_cleanup(self) -> None:
        record = self.record(
            event=self.event,
            event_team=self.event_team,
            state="pending_delete",
            delete_after=timezone.now(),
            last_error={"code": "occupied"},
        )
        new_end = self.ends_at + timedelta(days=1)
        self.event.ends_at = new_end
        self.event.save(update_fields=["ends_at"])
        record.refresh_from_db()
        self.assertNear(record.delete_after, new_end + timedelta(hours=6))
