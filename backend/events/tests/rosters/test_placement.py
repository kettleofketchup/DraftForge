import time
from collections.abc import Callable
from unittest.mock import patch

from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from events.constants import (
    MultiRosterFit,
    RosterPlacement,
    SeatKind,
    SignupAction,
    SignupStatus,
)
from events.models import Event, EventRoster, EventRosterSeat, EventSignup
from events.rosters.metrics import gate_org_user
from events.rosters.placement import (
    PLACEMENT_FIELDS,
    _to_fill,
    apply_decision,
    classify,
    clear_placement,
    decide_placement,
    event_rosters,
    seat_on,
    sync_placement_from_status,
)
from events.rosters.read_model import ready_check_population, roster_view
from events.signups.ledger import PLACEMENT_ACTIONS
from events.tests.rosters.helpers import RosterTestCase, mmr_gate, roster

HIGH = roster("high", 2, [mmr_gate(min=4000)])
LOW = roster("low", 2, [mmr_gate(min=2000, max=3999)])


@patch("events.discord.notify_signup_changed")
class PlacementTests(RosterTestCase):
    def _roster(self, event: object, key: str) -> EventRoster:
        return EventRoster.objects.get(event=event, key=key)

    def test_default_roster_writes_main_and_fill(self, _notify: object) -> None:
        event = self.make_event(max_players=1)
        seated = self.rsvp(event, self.make_user())
        waiting = self.rsvp(event, self.make_user())
        main = self._roster(event, "main")
        self.assertEqual(
            (seated.status, seated.placement, seated.roster_id, seated.fill_tier),
            (SignupStatus.APPROVED, RosterPlacement.MAIN, main.pk, None),
        )
        self.assertEqual(
            (waiting.status, waiting.placement, waiting.roster_id, waiting.fill_tier),
            (SignupStatus.WAITLISTED, RosterPlacement.FILL, main.pk, 0),
        )
        self.assertEqual(waiting.waitlist_position, 1)
        self.assertIsNotNone(seated.placed_at)

    def test_default_capacity_follows_max_players(self, _notify: object) -> None:
        event = self.make_event(max_players=1)
        self.rsvp(event, self.make_user())
        type(event).objects.filter(pk=event.pk).update(max_players=2)
        self.assertEqual(
            self.rsvp(event, self.make_user()).status, SignupStatus.APPROVED
        )

    def test_sole_roster(self, _notify: object) -> None:
        event = self.gated_event(HIGH, LOW)
        high = self.rsvp(event, self.member(4500))
        low = self.rsvp(event, self.member(3000))
        self.assertEqual(high.roster_id, self._roster(event, "high").pk)
        self.assertEqual(low.roster_id, self._roster(event, "low").pk)
        self.assertEqual({high.placement, low.placement}, {RosterPlacement.MAIN})

    def test_multi_fit_awaits_sort_with_its_signup_time(self, _notify: object) -> None:
        event = self.gated_event(
            roster("a", 2, [mmr_gate(min=3000)]), roster("b", 2, [mmr_gate(max=5000)])
        )
        signup = self.rsvp(event, self.member(4000))
        self.assertEqual(signup.placement, RosterPlacement.AWAITING_SORT)
        self.assertEqual(signup.status, SignupStatus.WAITLISTED)
        self.assertIsNone(signup.roster_id)
        self.assertIsNone(signup.waitlist_position)
        self.assertIsNotNone(signup.signed_up_at)
        self.assertIsNotNone(signup.line_seq)

    def test_multi_fit_first_roster(self, _notify: object) -> None:
        event = self.gated_event(
            roster("a", 2, [mmr_gate(min=3000)]),
            roster("b", 2, [mmr_gate(max=5000)]),
            multi_roster_fit=MultiRosterFit.FIRST_ROSTER,
        )
        signup = self.rsvp(event, self.member(4000))
        self.assertEqual(signup.placement, RosterPlacement.MAIN)
        self.assertEqual(signup.roster_id, self._roster(event, "a").pk)

    def test_fill_tiers_and_out_of_range(self, _notify: object) -> None:
        event = self.gated_event(HIGH)
        cases = [(3600, RosterPlacement.FILL, 1), (3100, RosterPlacement.FILL, 2)]
        for mmr, placement, tier in cases:
            with self.subTest(mmr=mmr):
                signup = self.rsvp(event, self.member(mmr))
                self.assertEqual(
                    (signup.placement, signup.fill_tier), (placement, tier)
                )
                self.assertEqual(signup.status, SignupStatus.WAITLISTED)
                self.assertIsNotNone(signup.waitlist_position)
        out = self.rsvp(event, self.member(2900))
        self.assertEqual(out.placement, RosterPlacement.OUT_OF_RANGE)
        self.assertIsNone(out.roster_id)
        self.assertIsNone(out.waitlist_position)
        self.assertNotIn(
            out.pk, ready_check_population(event).values_list("pk", flat=True)
        )

    def test_nearest_tie_awaits_sort(self, _notify: object) -> None:
        event = self.gated_event(
            roster("high", 2, [mmr_gate(min=4000)]),
            roster("low", 2, [mmr_gate(max=3000)]),
        )
        signup = self.rsvp(event, self.member(3500))
        self.assertEqual(signup.placement, RosterPlacement.AWAITING_SORT)
        self.assertIn(
            signup.pk, ready_check_population(event).values_list("pk", flat=True)
        )

    def test_missing_metric(self, _notify: object) -> None:
        event = self.gated_event(HIGH)
        self.assertEqual(
            self.rsvp(event, self.member()).placement, RosterPlacement.OUT_OF_RANGE
        )
        last = self.gated_event(
            roster(
                "high", 2, [mmr_gate(min=4000, band_count=3, on_missing="last_tier")]
            )
        )
        signup = self.rsvp(last, self.member())
        self.assertEqual(
            (signup.placement, signup.fill_tier), (RosterPlacement.FILL, 3)
        )

    def test_every_gate_must_pass(self, _notify: object) -> None:
        event = self.gated_event(
            roster(
                "high",
                2,
                [
                    mmr_gate(min=4000),
                    mmr_gate(
                        metric="dota_battle_cup_tier", min=5, band_size=1, band_count=0
                    ),
                ],
            )
        )
        signup = self.rsvp(event, self.member(4500, battle_cup=3))
        self.assertEqual(signup.placement, RosterPlacement.OUT_OF_RANGE)
        self.assertNotEqual(signup.status, SignupStatus.APPROVED)

    def test_special_seats_reduce_general_capacity(self, _notify: object) -> None:
        for kind in (SeatKind.RESERVED, SeatKind.CAPTAIN, SeatKind.HELD):
            with self.subTest(kind=kind):
                event = self.gated_event(roster("main", 3))
                main = event_rosters(event)[0]
                EventRosterSeat.objects.create(roster=main, kind=kind)
                EventRosterSeat.objects.create(roster=main, kind=kind)
                first = self.rsvp(event, self.make_user())
                second = self.rsvp(event, self.make_user())
                self.assertEqual(first.placement, RosterPlacement.MAIN)
                self.assertEqual(second.placement, RosterPlacement.FILL)

    def test_priority_seat_reduces_general_capacity(self, _notify: object) -> None:
        event = self.gated_event(
            roster(
                "main",
                2,
                seats=[{"kind": "priority", "count": 1, "role_id": "1" * 18}],
            )
        )
        self.assertEqual(
            self.rsvp(event, self.make_user()).placement, RosterPlacement.MAIN
        )
        self.assertEqual(
            self.rsvp(event, self.make_user()).placement, RosterPlacement.FILL
        )

    def test_classify_reports_every_roster(self, _notify: object) -> None:
        event = self.gated_event(HIGH, LOW)
        user = self.member(3600)
        org_user = gate_org_user(self.org.pk, user.pk)
        distances = classify(event, org_user).distances
        rosters = {r.key: r.pk for r in event_rosters(event)}
        self.assertEqual(distances, {rosters["high"]: 1, rosters["low"]: 0})

    def test_roster_view_api(self, _notify: object) -> None:
        event = self.gated_event(HIGH, LOW)
        seated = self.rsvp(event, self.member(4500))
        low_fill = self.rsvp(event, self.member(1200))
        out = self.rsvp(event, self.member(500))
        view = roster_view(event)
        by_key = {r.key: r for r in view.rosters}
        self.assertEqual([e.signup for e in by_key["high"].main], [seated.pk])
        self.assertEqual(by_key["high"].open_seats, 1)
        self.assertEqual([e.signup for e in by_key["low"].fill], [low_fill.pk])
        self.assertEqual(by_key["low"].fill[0].fill_tier, 2)
        self.assertEqual([e.signup for e in view.out_of_range], [out.pk])

        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.get(f"/api/events/{event.pk}/rosters/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["rosters"]), 2)
        client.force_authenticate(self.unrelated_user)
        self.assertEqual(
            client.get(f"/api/events/{event.pk}/rosters/").status_code, 403
        )


@patch("events.discord.notify_signup_changed")
class StaffPlacementFoundationsTests(RosterTestCase):
    def _forced_row(self) -> tuple[Event, EventSignup]:
        event = self.make_event(max_players=5)
        signup = self.rsvp(event, self.make_user())
        EventSignup.objects.filter(pk=signup.pk).update(forced=True)
        return event, self.fresh(signup)

    def test_staff_placed_action_is_placement_action(self, _notify: object) -> None:
        self.assertIn(SignupAction.STAFF_PLACED, PLACEMENT_ACTIONS)

    def test_forced_in_placement_fields(self, _notify: object) -> None:
        self.assertIn("forced", PLACEMENT_FIELDS)

    def test_engine_writers_reset_forced(self, _notify: object) -> None:
        def sync_waitlisted(signup: EventSignup, event: Event) -> list[str]:
            signup.status = SignupStatus.WAITLISTED
            signup.placement = RosterPlacement.NONE
            signup.roster = None
            return sync_placement_from_status(signup, event)

        writers: dict[str, Callable[[EventSignup, Event], list[str]]] = {
            "seat_on": lambda s, e: seat_on(s, s.roster),
            "clear_placement": lambda s, e: clear_placement(s),
            "_to_fill": lambda s, e: _to_fill(s, e, locked=False),
            "apply_decision": lambda s, e: apply_decision(
                s,
                decide_placement(e, s.user_id),
                seated_status=SignupStatus.APPROVED,
                event=e,
            ),
            "sync_placement_from_status": sync_waitlisted,
        }
        for name, write in writers.items():
            with self.subTest(writer=name):
                event, signup = self._forced_row()
                self.assertTrue(signup.forced)
                fields = write(signup, event)
                self.assertIs(signup.forced, False)
                self.assertIn("forced", fields)

    def test_to_fill_explicit_roster_and_tier(self, _notify: object) -> None:
        event = self.gated_event(
            roster("a", 2, [mmr_gate(max=3500)]),
            roster("b", 2, [mmr_gate(min=4000)]),
        )
        a, b = event_rosters(event)
        signup = self.rsvp(event, self.member(3000))

        signup.roster = None
        _to_fill(signup, event, locked=False, roster=b, tier=0)
        self.assertEqual((signup.roster_id, signup.fill_tier), (b.pk, 0))

        signup.roster = None
        _to_fill(signup, event, locked=False)
        self.assertEqual((signup.roster_id, signup.fill_tier), (a.pk, 0))

        signup.roster = b
        _to_fill(signup, event, locked=True)
        self.assertEqual((signup.roster_id, signup.fill_tier), (b.pk, 2))
        self.assertTrue(signup.placement_locked)


@patch("events.discord.notify_signup_changed")
class PlacementScaleTests(RosterTestCase):
    def test_one_placement_at_250_signups(self, _notify: object) -> None:
        event = self.gated_event(HIGH, LOW)
        users = [self.member(3000 + (i % 40) * 50) for i in range(250)]
        EventSignup.objects.bulk_create(
            EventSignup(event=event, user=u, status=SignupStatus.WAITLISTED)
            for u in users[:249]
        )
        event_rosters(event)

        def place(user_pk: int) -> int:
            with CaptureQueriesContext(connection) as ctx, transaction.atomic():
                decide_placement(event, user_pk)
            return len(ctx.captured_queries)

        few = self.gated_event(HIGH, LOW)
        event_rosters(few)
        self.assertEqual(place(users[249].pk), _queries(few, users[249].pk))
        started = time.perf_counter()
        place(users[249].pk)
        self.assertLess(time.perf_counter() - started, 0.2)


def _queries(event: object, user_pk: int) -> int:
    with CaptureQueriesContext(connection) as ctx, transaction.atomic():
        decide_placement(event, user_pk)  # type: ignore[arg-type]
    return len(ctx.captured_queries)
