from datetime import date, time, timedelta
from typing import Any
from unittest.mock import patch

from django.utils import timezone as tz
from rest_framework.test import APIClient

from events.constants import EventState, RepeatFrequency, SeatKind, SignupStatus
from events.models import (
    Event,
    EventRepeater,
    EventRoster,
    EventRosterSeat,
    EventSignup,
)
from events.repeater import (
    create_off_schedule_event,
    generate_events_for_repeater,
    sync_future_events,
)
from events.rosters.backfill import backfill_event_rosters
from events.rosters.materialize import ensure_rosters, materialize_rosters
from events.tests.base import EventTestCase

ROLE_ID = "123456789012345678"
TWO_ROSTERS: dict[str, Any] = {
    "rosters": [
        {
            "key": "high",
            "name": "High",
            "capacity": 10,
            "gates": [{"metric": "dota_mmr_verified", "min": 4000, "band_size": 500}],
            "special_seats": [{"kind": "captain", "count": 2}],
        },
        {
            "key": "low",
            "name": "Low",
            "capacity": 6,
            "special_seats": [
                {"kind": "priority", "count": 1, "role_id": ROLE_ID},
            ],
        },
    ]
}


def _shape(event: Event) -> list[tuple[str, str, int, int | None, int]]:
    return [
        (r.key, r.name, r.order, r.capacity, r.seats.count())
        for r in EventRoster.objects.nocache().filter(event=event)
    ]


class MaterializeTests(EventTestCase):
    def _event(self, **kwargs: Any) -> Event:
        defaults: dict[str, Any] = {
            "organization": self.org,
            "name": "Roster event",
            "scheduled_at": tz.now() + timedelta(days=3),
            "state": EventState.UPCOMING,
        }
        return Event.objects.create(**{**defaults, **kwargs})

    def test_null_template_gives_default_roster(self) -> None:
        event = self._event(max_players=12)
        materialize_rosters(event)
        self.assertEqual(_shape(event), [("main", "Main", 0, 12, 0)])

    def test_unlimited_event_has_unlimited_roster(self) -> None:
        event = self._event()
        materialize_rosters(event)
        self.assertEqual(_shape(event), [("main", "Main", 0, None, 0)])

    def test_template_rosters_and_seats(self) -> None:
        event = self._event(roster_template=TWO_ROSTERS)
        materialize_rosters(event)
        self.assertEqual(
            _shape(event), [("high", "High", 0, 10, 2), ("low", "Low", 1, 6, 1)]
        )
        seat = EventRosterSeat.objects.nocache().get(roster__key="low")
        self.assertEqual((seat.kind, seat.role_id), (SeatKind.PRIORITY, ROLE_ID))
        high = EventRoster.objects.nocache().get(event=event, key="high")
        self.assertEqual(high.gates[0]["min"], 4000)

    def test_rerun_is_idempotent(self) -> None:
        event = self._event(roster_template=TWO_ROSTERS)
        first = [r.pk for r in materialize_rosters(event)]
        seats = list(EventRosterSeat.objects.nocache().values_list("pk", flat=True))
        self.assertEqual([r.pk for r in materialize_rosters(event)], first)
        self.assertEqual(
            list(EventRosterSeat.objects.nocache().values_list("pk", flat=True)), seats
        )

    def test_template_change_rebuilds_without_signups(self) -> None:
        event = self._event(roster_template=TWO_ROSTERS)
        materialize_rosters(event)
        event.roster_template = None
        event.max_players = 8
        materialize_rosters(event)
        self.assertEqual(_shape(event), [("main", "Main", 0, 8, 0)])

    def test_listed_signups_skip_structure_but_follow_capacity(self) -> None:
        event = self._event(max_players=10)
        materialize_rosters(event)
        EventSignup.objects.create(
            event=event, user=self.user, status=SignupStatus.RSVP
        )
        event.max_players = 14
        event.roster_template = TWO_ROSTERS
        with self.assertLogs("events.rosters.materialize", level="INFO") as logs:
            materialize_rosters(event)
        self.assertEqual(_shape(event), [("main", "Main", 0, 10, 0)])
        self.assertIn("roster_sync_skipped", "".join(logs.output))

        event.roster_template = None
        materialize_rosters(event)
        self.assertEqual(_shape(event), [("main", "Main", 0, 14, 0)])

    def test_withdrawn_signups_do_not_lock(self) -> None:
        event = self._event(max_players=10)
        materialize_rosters(event)
        EventSignup.objects.create(
            event=event, user=self.user, status=SignupStatus.CANCELLED
        )
        event.roster_template = TWO_ROSTERS
        materialize_rosters(event)
        self.assertEqual([r[0] for r in _shape(event)], ["high", "low"])

    def test_held_seat_survives(self) -> None:
        event = self._event(roster_template=TWO_ROSTERS)
        materialize_rosters(event)
        low = EventRoster.objects.nocache().get(event=event, key="low")
        held = EventRosterSeat.objects.create(
            roster=low, kind=SeatKind.HELD, held_for_note="Late arrival"
        )
        event.roster_template = {"rosters": [TWO_ROSTERS["rosters"][0]]}
        materialize_rosters(event)
        self.assertTrue(EventRosterSeat.objects.nocache().filter(pk=held.pk).exists())
        self.assertEqual([r[0] for r in _shape(event)], ["high", "low"])

    def test_ensure_rosters_materializes_once(self) -> None:
        event = self._event(max_players=4)
        first = ensure_rosters(event)
        self.assertEqual([r.key for r in first], ["main"])
        self.assertEqual([r.pk for r in ensure_rosters(event)], [first[0].pk])


class MaterializeCallSiteTests(EventTestCase):
    def _repeater(self, **kwargs: Any) -> EventRepeater:
        defaults: dict[str, Any] = {
            "organization": self.org,
            "name": "Roster series",
            "frequency": RepeatFrequency.WEEKLY,
            "day_of_week": 2,
            "time_of_day": time(19, 0),
            "starts_at": date(2026, 3, 1),
            "generate_days_ahead": 7,
            "is_active": True,
            "created_by": self.admin,
            "max_players": 10,
        }
        return EventRepeater.objects.create(**{**defaults, **kwargs})

    def test_api_create_materializes(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.admin)
        resp = client.post(
            "/api/events/",
            {
                "organization": self.org.pk,
                "name": "API rosters",
                "scheduled_at": (tz.now() + timedelta(days=5)).isoformat(),
                "roster_template": TWO_ROSTERS,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        event = Event.objects.nocache().get(pk=resp.json()["id"])
        self.assertEqual([r[0] for r in _shape(event)], ["high", "low"])

    def test_api_update_follows_max_players(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.admin)
        materialize_rosters(self.event)
        resp = client.patch(
            f"/api/events/{self.event.pk}/", {"max_players": 7}, format="json"
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(_shape(self.event), [("main", "Main", 0, 7, 0)])

    @patch("events.repeater._today", return_value=date(2026, 3, 2))
    def test_generated_event_uses_series_template(self, _today: Any) -> None:
        repeater = self._repeater(roster_template=TWO_ROSTERS)
        (event,) = generate_events_for_repeater(repeater)
        self.assertEqual([r[0] for r in _shape(event)], ["high", "low"])

    @patch("events.repeater._today", return_value=date(2026, 3, 2))
    def test_generated_event_default_roster(self, _today: Any) -> None:
        (event,) = generate_events_for_repeater(self._repeater())
        self.assertEqual(_shape(event), [("main", "Main", 0, 10, 0)])

    @patch("events.repeater._today", return_value=date(2026, 3, 2))
    def test_sync_applies_series_template(self, _today: Any) -> None:
        repeater = self._repeater()
        (event,) = generate_events_for_repeater(repeater)
        repeater.roster_template = TWO_ROSTERS
        repeater.save()
        sync_future_events(repeater)
        self.assertEqual([r[0] for r in _shape(event)], ["high", "low"])

    def test_off_schedule_event_materializes(self) -> None:
        repeater = self._repeater(max_players=6)
        event = create_off_schedule_event(
            repeater,
            scheduled_at=tz.now() + timedelta(days=2, minutes=7),
            created_by=self.admin,
        )
        self.assertEqual(_shape(event), [("main", "Main", 0, 6, 0)])


class BackfillTests(EventTestCase):
    def test_backfill_maps_statuses_once(self) -> None:
        self.event.max_players = 2
        self.event.save()
        rsvp = EventSignup.objects.create(
            event=self.event, user=self.user, status=SignupStatus.RSVP
        )
        waiting = EventSignup.objects.create(
            event=self.event, user=self.admin, status=SignupStatus.WAITLISTED
        )
        gone = EventSignup.objects.create(
            event=self.event, user=self.league_staff, status=SignupStatus.CANCELLED
        )
        self.assertEqual(
            backfill_event_rosters(Event.objects.filter(pk=self.event.pk)), 1
        )
        main = EventRoster.objects.nocache().get(event=self.event)
        rows = {
            s.pk: (s.roster_id, s.placement, s.fill_tier)
            for s in EventSignup.objects.nocache().filter(event=self.event)
        }
        self.assertEqual(rows[rsvp.pk], (main.pk, "main", None))
        self.assertEqual(rows[waiting.pk], (main.pk, "fill", 0))
        self.assertEqual(rows[gone.pk], (None, "none", None))
        self.assertEqual(
            backfill_event_rosters(Event.objects.filter(pk=self.event.pk)), 0
        )
