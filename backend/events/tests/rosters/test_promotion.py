from collections.abc import Callable
from typing import Any
from unittest.mock import patch

from django.db import transaction

from events.constants import (
    PreCullPromotion,
    RosterPlacement,
    SignupAction,
    SignupStatus,
)
from events.models import Event, EventSignup, SignupLedgerEntry
from events.rosters.placement import event_rosters, fill_open_seats
from events.signals_rosters import seat_assigned, seat_released, signup_promoted
from events.signups.lifecycle import (
    NO_OPEN_SEAT_MESSAGE,
    NOT_SORTED_MESSAGE,
    approve_signup,
    cancel_signup,
    create_tentative_signup,
    decline_signup,
    reject_signup,
)
from events.signups.waitlist import demote_to_waitlist
from events.tests.actors import SYSTEM
from events.tests.rosters.helpers import RosterTestCase, mmr_gate, roster

GATED = roster("high", 1, [mmr_gate(min=4000)])


@patch("events.discord.notify_signup_changed")
class PromotionPolicyTests(RosterTestCase):
    def _line(
        self, **fields: Any
    ) -> tuple[Event, EventSignup, EventSignup, EventSignup]:
        event = self.gated_event(GATED, **fields)
        seated = self.rsvp(event, self.member(4500))
        tier1 = self.rsvp(event, self.member(3600))
        tier0 = self.rsvp(event, self.member(4200))
        self.assertEqual(
            [s.placement for s in (seated, tier1, tier0)],
            [RosterPlacement.MAIN, RosterPlacement.FILL, RosterPlacement.FILL],
        )
        return event, seated, tier1, tier0

    def test_line_order_promotes_lower_tier_first_then_others(self, _n: Any) -> None:
        event, seated, tier1, tier0 = self._line()
        cancel_signup(seated, actor=SYSTEM)
        self.assertEqual(self.fresh(tier0).placement, RosterPlacement.MAIN)
        self.assertEqual(self.fresh(tier1).status, SignupStatus.WAITLISTED)
        cancel_signup(self.fresh(tier0), actor=SYSTEM)
        promoted = self.fresh(tier1)
        self.assertEqual(promoted.status, SignupStatus.APPROVED)
        self.assertEqual(
            (promoted.placement, promoted.roster_id, promoted.fill_tier),
            (RosterPlacement.MAIN, event_rosters(event)[0].pk, None),
        )

    def test_main_tier0_only_holds_other_tiers(self, _n: Any) -> None:
        event, seated, tier1, tier0 = self._line(
            pre_cull_promotion=PreCullPromotion.MAIN_TIER0_ONLY
        )
        cancel_signup(seated, actor=SYSTEM)
        self.assertEqual(self.fresh(tier0).placement, RosterPlacement.MAIN)
        cancel_signup(self.fresh(tier0), actor=SYSTEM)
        self.assertEqual(self.fresh(tier1).status, SignupStatus.WAITLISTED)

        with transaction.atomic():
            promoted = fill_open_seats(event_rosters(event)[0], phase="post_cull")
        self.assertEqual([p.pk for p in promoted], [tier1.pk])

    def test_locked_rows_are_passed_over(self, _n: Any) -> None:
        _event, seated, tier1, tier0 = self._line()
        EventSignup.objects.filter(pk=tier0.pk).update(placement_locked=True)
        cancel_signup(seated, actor=SYSTEM)
        self.assertEqual(self.fresh(tier0).status, SignupStatus.WAITLISTED)
        self.assertEqual(self.fresh(tier1).placement, RosterPlacement.MAIN)

    def test_out_of_range_and_awaiting_sort_never_promoted(self, _n: Any) -> None:
        event = self.gated_event(
            roster("a", 1, [mmr_gate(min=4000, band_count=0)]),
            roster("b", 1, [mmr_gate(min=4000, band_count=0)]),
        )
        held = self.rsvp(event, self.member(4500))
        out = self.rsvp(event, self.member(1000))
        self.assertEqual(held.placement, RosterPlacement.AWAITING_SORT)
        self.assertEqual(out.placement, RosterPlacement.OUT_OF_RANGE)
        with transaction.atomic():
            for r in event_rosters(event):
                self.assertEqual(fill_open_seats(r, phase="post_cull"), [])
        self.assertEqual(self.fresh(held).status, SignupStatus.WAITLISTED)
        self.assertEqual(self.fresh(out).status, SignupStatus.WAITLISTED)


@patch("events.discord.notify_signup_changed")
class DepartureRefillTests(RosterTestCase):
    def test_every_departure_refills(self, _n: Any) -> None:
        def staff(fn: Callable[..., Any]) -> Callable[[Event, EventSignup], Any]:
            return lambda _e, s: fn(s, actor=SYSTEM)

        departures: dict[str, Callable[[Event, EventSignup], Any]] = {
            "cancel": staff(cancel_signup),
            "reject": staff(reject_signup),
            "demote": staff(demote_to_waitlist),
            "decline": lambda e, s: decline_signup(e, s.user, actor=SYSTEM),
            "maybe": lambda e, s: create_tentative_signup(e, s.user, actor=SYSTEM),
        }
        for name, depart in departures.items():
            with self.subTest(name):
                event = self.make_event(max_players=1)
                seated = self.rsvp(event, self.make_user())
                waiting = self.rsvp(event, self.make_user())
                depart(event, seated)
                promoted = self.fresh(waiting)
                self.assertEqual(promoted.placement, RosterPlacement.MAIN)
                self.assertEqual(promoted.status, SignupStatus.APPROVED)
                left = self.fresh(seated)
                self.assertNotEqual(left.placement, RosterPlacement.MAIN)
                self.assertTrue(
                    SignupLedgerEntry.objects.filter(
                        signup=promoted, action=SignupAction.PROMOTED
                    ).exists()
                )

    def test_departure_from_one_roster_refills_that_roster(self, _n: Any) -> None:
        event = self.gated_event(
            roster("high", 1, [mmr_gate(min=4000)]),
            roster("low", 1, [mmr_gate(max=3999)]),
        )
        high = self.rsvp(event, self.member(4500))
        low = self.rsvp(event, self.member(3000))
        low_fill = self.rsvp(event, self.member(3100))
        cancel_signup(high, actor=SYSTEM)
        self.assertEqual(self.fresh(low_fill).status, SignupStatus.WAITLISTED)
        cancel_signup(low, actor=SYSTEM)
        self.assertEqual(self.fresh(low_fill).placement, RosterPlacement.MAIN)

    def test_signals_fire_on_commit(self, _n: Any) -> None:
        received: list[str] = []

        def on(name: str) -> Callable[..., None]:
            return lambda **_kw: received.append(name)

        handlers = {
            seat_assigned: on("assigned"),
            signup_promoted: on("promoted"),
            seat_released: on("released"),
        }
        for signal, handler in handlers.items():
            signal.connect(handler)
            self.addCleanup(signal.disconnect, handler)
        event = self.make_event(max_players=1)
        with self.captureOnCommitCallbacks(execute=True):
            seated = self.rsvp(event, self.make_user())
            self.rsvp(event, self.make_user())
        with self.captureOnCommitCallbacks(execute=True):
            cancel_signup(seated, actor=SYSTEM)
        self.assertEqual(received, ["assigned", "released", "promoted"])


@patch("events.discord.notify_signup_changed")
class ApprovalSeatTests(RosterTestCase):
    def test_fill_member_is_approved_only_into_an_open_seat(self, _n: Any) -> None:
        event = self.make_event(max_players=1, auto_approve=False)
        seated = self.rsvp(event, self.make_user())
        waiting = self.rsvp(event, self.make_user())
        self.assertEqual(waiting.status, SignupStatus.WAITLISTED)
        with self.assertRaisesMessage(ValueError, NO_OPEN_SEAT_MESSAGE):
            approve_signup(waiting, actor=SYSTEM)
        self.assertEqual(self.fresh(waiting).status, SignupStatus.WAITLISTED)

        Event.objects.filter(pk=event.pk).update(max_players=2)
        approve_signup(self.fresh(waiting), actor=SYSTEM)
        self.assertEqual(self.fresh(waiting).placement, RosterPlacement.MAIN)
        self.assertEqual(self.fresh(seated).status, SignupStatus.RSVP)

    def test_unsorted_member_cannot_be_approved(self, _n: Any) -> None:
        event = self.gated_event(GATED)
        out = self.rsvp(event, self.member(100))
        with self.assertRaisesMessage(ValueError, NOT_SORTED_MESSAGE):
            approve_signup(out, actor=SYSTEM)
