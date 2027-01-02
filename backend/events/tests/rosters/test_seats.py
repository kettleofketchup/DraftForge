from typing import Any
from unittest.mock import patch

from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from events.constants import (
    ActorRole,
    EventState,
    RosterPlacement,
    SeatKind,
    SignupAction,
    SignupMeans,
    SignupStatus,
)
from events.exceptions import SpotTransferRefused
from events.models import Event, EventRosterSeat, EventSignup, SignupLedgerEntry
from events.rosters.materialize import materialize_rosters
from events.rosters.placement import event_rosters, open_general_seats, refill_event
from events.rosters.read_model import roster_view
from events.rosters.seat_grant import SEAT_REMOVED_MESSAGE, SEAT_TAKEN_MESSAGE
from events.rosters.seats import (
    HOLD_FILLED_MESSAGE,
    HOLD_FULL_MESSAGE,
    NOT_HELD_MESSAGE,
    SeatRefused,
    cancel_hold,
    grant_seat,
    hold_seat,
    release_seat,
)
from events.signups.ledger import SignupActor
from events.signups.lifecycle import (
    cancel_signup,
    create_tentative_signup,
    reject_signup,
)
from events.signups.merge import merge_user_signups
from events.signups.overrides import OverrideRequired, StaffReasonRequired
from events.signups.transfer import transfer_spot
from events.signups.waitlist import demote_to_waitlist
from events.tests.actors import SYSTEM
from events.tests.rosters.helpers import RosterTestCase, mmr_gate, roster
from org.settings_constants import StaffOverridePolicy
from tests.helpers.override_policy import set_org_override_policy

CAPTAINS = roster("main", 3, seats=[{"kind": "captain", "count": 1}])


class SeatTestCase(RosterTestCase):
    def setUp(self) -> None:
        super().setUp()
        notify = patch("events.discord.notify_signup_changed")
        notify.start()
        self.addCleanup(notify.stop)
        self.staff = SignupActor(
            user=self.admin, role=ActorRole.STAFF, means=SignupMeans.WEB
        )

    def seat(self, event: Event, kind: str = SeatKind.CAPTAIN) -> EventRosterSeat:
        return EventRosterSeat.objects.get(roster__event=event, kind=kind)

    def full_event(
        self, template: dict[str, Any] = CAPTAINS
    ) -> tuple[Event, list[EventSignup], list[EventSignup]]:
        """Capacity 3 with one captain seat: two seated, two on the fill list."""
        event = self.gated_event(template)
        seated = [self.rsvp(event, self.make_user()) for _ in range(2)]
        waiting = [self.rsvp(event, self.make_user()) for _ in range(2)]
        self.assertEqual(
            [s.status for s in seated + waiting],
            [SignupStatus.APPROVED] * 2 + [SignupStatus.WAITLISTED] * 2,
        )
        return event, seated, waiting

    def grant(self, seat: EventRosterSeat, signup: EventSignup) -> EventRosterSeat:
        return grant_seat(seat, signup, actor=self.staff, reason="captain")


class ReservedSeatsNeverAutoFillTests(SeatTestCase):
    def test_departure_never_fills_a_captain_or_reserved_seat(self) -> None:
        event, seated, waiting = self.full_event(
            roster(
                "main",
                4,
                seats=[
                    {"kind": "captain", "count": 1},
                    {"kind": "reserved", "count": 1},
                ],
            )
        )
        cancel_signup(seated[0], actor=SYSTEM)
        cancel_signup(seated[1], actor=SYSTEM)
        self.assertEqual(
            [self.fresh(s).status for s in waiting], [SignupStatus.APPROVED] * 2
        )
        self.assertFalse(
            EventRosterSeat.objects.filter(
                roster__event=event, signup__isnull=False
            ).exists()
        )


class GrantTests(SeatTestCase):
    def test_grant_from_fill_list_promotes_without_displacing(self) -> None:
        event, seated, waiting = self.full_event()
        seat = self.grant(self.seat(event), waiting[0])

        granted = self.fresh(waiting[0])
        self.assertEqual(granted.status, SignupStatus.APPROVED)
        self.assertEqual(granted.placement, RosterPlacement.MAIN)
        self.assertIsNone(granted.waitlist_position)
        self.assertEqual(seat.signup_id, granted.pk)
        self.assertEqual(seat.granted_by_id, self.admin.pk)
        self.assertIsNotNone(seat.granted_at)
        self.assertEqual(
            [self.fresh(s).status for s in seated], [SignupStatus.APPROVED] * 2
        )
        self.assertEqual(self.fresh(waiting[1]).status, SignupStatus.WAITLISTED)
        roster_row = event_rosters(event)[0]
        self.assertEqual(open_general_seats(event, roster_row, first=True), 0)

    def test_grant_from_general_seat_refills_it_from_the_line(self) -> None:
        event, seated, waiting = self.full_event()
        self.grant(self.seat(event), seated[0])
        self.assertEqual(self.fresh(seated[0]).status, SignupStatus.APPROVED)
        self.assertEqual(self.fresh(waiting[0]).status, SignupStatus.APPROVED)
        self.assertEqual(self.fresh(waiting[1]).status, SignupStatus.WAITLISTED)

    def test_grant_from_another_roster_refills_that_roster(self) -> None:
        event = self.gated_event(
            roster(
                "high",
                2,
                [mmr_gate(min=4000)],
                seats=[{"kind": "reserved", "count": 1}],
            ),
            roster("low", 1, [mmr_gate(max=3999)]),
        )
        low_seated = self.rsvp(event, self.member(3000))
        low_waiting = self.rsvp(event, self.member(3100))
        self.assertEqual(low_waiting.status, SignupStatus.WAITLISTED)
        high = event_rosters(event)[0]
        self.grant(self.seat(event, SeatKind.RESERVED), low_seated)

        moved = self.fresh(low_seated)
        self.assertEqual(
            (moved.roster_id, moved.placement), (high.pk, RosterPlacement.MAIN)
        )
        self.assertEqual(self.fresh(low_waiting).status, SignupStatus.APPROVED)

    def test_grant_places_an_awaiting_sort_member(self) -> None:
        event = self.gated_event(
            roster(
                "a", 2, [mmr_gate(min=3000)], seats=[{"kind": "captain", "count": 1}]
            ),
            roster("b", 2, [mmr_gate(min=3000)]),
        )
        held = self.rsvp(event, self.member(3500))
        self.assertEqual(held.placement, RosterPlacement.AWAITING_SORT)
        self.grant(self.seat(event), held)
        placed = self.fresh(held)
        self.assertEqual(
            (placed.status, placed.placement, placed.roster_id),
            (SignupStatus.APPROVED, RosterPlacement.MAIN, event_rosters(event)[0].pk),
        )

    def test_grant_records_actor_and_reason(self) -> None:
        event, _seated, waiting = self.full_event()
        seat = self.grant(self.seat(event), waiting[0])
        entry = SignupLedgerEntry.objects.get(
            event=event, action=SignupAction.SEAT_GRANTED
        )
        self.assertEqual(entry.actor_user_id, self.admin.pk)
        self.assertEqual(entry.reason, "captain")
        self.assertEqual(entry.after["extra"]["seat_id"], seat.pk)
        self.assertEqual(entry.after["extra"]["seat_kind"], SeatKind.CAPTAIN)

    def test_grant_needs_a_reason(self) -> None:
        event, _seated, waiting = self.full_event()
        with self.assertRaises(StaffReasonRequired):
            grant_seat(self.seat(event), waiting[0], actor=self.staff, reason="  ")
        self.assertIsNone(self.seat(event).signup_id)

    def test_grant_refusals(self) -> None:
        event, seated, waiting = self.full_event()
        seat = self.seat(event)
        self.grant(seat, waiting[0])
        with self.assertRaisesMessage(SeatRefused, SEAT_TAKEN_MESSAGE):
            self.grant(seat, waiting[1])

        cancel_signup(self.fresh(seated[0]), actor=SYSTEM)
        reserved = EventRosterSeat.objects.create(
            roster=event_rosters(event)[0], kind=SeatKind.RESERVED
        )
        with self.assertRaisesMessage(SeatRefused, SEAT_REMOVED_MESSAGE):
            self.grant(reserved, self.fresh(seated[0]))
        maybe = create_tentative_signup(event, self.make_user(), actor=SYSTEM)
        set_org_override_policy(
            self.org, StaffOverridePolicy.CONFIRM, ["maybe_special_seat"]
        )
        with self.assertRaises(OverrideRequired) as caught:
            self.grant(reserved, maybe)
        self.assertEqual(
            [v.code for v in caught.exception.violations], ["maybe_special_seat"]
        )
        reserved.refresh_from_db()
        self.assertIsNone(reserved.signup_id)
        set_org_override_policy(self.org, StaffOverridePolicy.SILENT)
        self.grant(reserved, maybe)
        reserved.refresh_from_db()
        self.assertEqual(reserved.signup_id, maybe.pk)
        entry = SignupLedgerEntry.objects.get(
            signup=maybe, action=SignupAction.SEAT_GRANTED
        )
        self.assertEqual(entry.rules_overridden, ["maybe_special_seat"])
        self.grant(reserved, maybe)
        self.assertEqual(
            SignupLedgerEntry.objects.filter(
                signup=maybe, action=SignupAction.SEAT_GRANTED
            ).count(),
            1,
        )

        allowed = EventRosterSeat.objects.create(
            roster=event_rosters(event)[0], kind=SeatKind.RESERVED, maybe_allowed=True
        )
        other = create_tentative_signup(event, self.make_user(), actor=SYSTEM)
        self.grant(allowed, other)
        allowed.refresh_from_db()
        self.assertEqual(allowed.signup_id, other.pk)
        self.assertEqual(self.fresh(other).status, SignupStatus.APPROVED)

    def test_moving_between_special_seats_leaves_the_old_one_empty(self) -> None:
        event, seated, waiting = self.full_event(
            roster(
                "main",
                4,
                seats=[
                    {"kind": "captain", "count": 1},
                    {"kind": "reserved", "count": 1},
                ],
            )
        )
        captain, reserved = self.seat(event), self.seat(event, SeatKind.RESERVED)
        self.grant(captain, waiting[0])
        self.grant(reserved, waiting[0])
        captain.refresh_from_db()
        reserved.refresh_from_db()
        self.assertIsNone(captain.signup_id)
        self.assertEqual(reserved.signup_id, waiting[0].pk)
        self.assertEqual(self.fresh(waiting[1]).status, SignupStatus.WAITLISTED)


class ReleaseTests(SeatTestCase):
    def test_release_to_fill_requeues_and_refills_by_policy(self) -> None:
        event, seated, waiting = self.full_event()
        seat = self.grant(self.seat(event), waiting[0])
        release_seat(seat, actor=self.staff, reason="not captain", to="fill")

        seat.refresh_from_db()
        self.assertIsNone(seat.signup_id)
        self.assertIsNone(seat.granted_by_id)
        back = self.fresh(waiting[0])
        self.assertEqual(back.status, SignupStatus.WAITLISTED)
        self.assertEqual(back.placement, RosterPlacement.FILL)
        self.assertFalse(back.placement_locked)
        self.assertEqual(
            SignupLedgerEntry.objects.filter(
                event=event, action=SignupAction.SEAT_RELEASED, reason="not captain"
            ).count(),
            1,
        )

    def test_release_to_fill_takes_an_open_general_seat(self) -> None:
        event, seated, waiting = self.full_event()
        seat = self.grant(self.seat(event), waiting[0])
        EventSignup.objects.filter(pk=seated[0].pk).update(
            status=SignupStatus.CANCELLED
        )
        release_seat(seat, actor=self.staff, reason="general", to="fill")
        self.assertEqual(self.fresh(waiting[0]).placement, RosterPlacement.MAIN)

    def test_release_to_none_withdraws_the_member(self) -> None:
        event, _seated, waiting = self.full_event()
        seat = self.grant(self.seat(event), waiting[0])
        release_seat(seat, actor=self.staff, reason="gone", to="none")
        self.assertEqual(self.fresh(waiting[0]).status, SignupStatus.CANCELLED)
        self.assertEqual(
            list(
                SignupLedgerEntry.objects.filter(
                    event=event, subject_user=waiting[0].user
                ).values_list("action", flat=True)
            )[-2:],
            [SignupAction.SEAT_RELEASED, SignupAction.WITHDREW],
        )

    def test_release_of_an_empty_seat_is_refused(self) -> None:
        event, _seated, _waiting = self.full_event()
        with self.assertRaises(SeatRefused):
            release_seat(self.seat(event), actor=self.staff, reason="x")


class DepartureVacatesSeatTests(SeatTestCase):
    def _granted(self) -> tuple[Event, EventRosterSeat, EventSignup, EventSignup]:
        event, _seated, waiting = self.full_event()
        seat = self.grant(self.seat(event), waiting[0])
        return event, seat, self.fresh(waiting[0]), waiting[1]

    def assert_vacated(self, seat: EventRosterSeat, waiting: EventSignup) -> None:
        seat.refresh_from_db()
        self.assertIsNone(seat.signup_id)
        self.assertEqual(self.fresh(waiting).status, SignupStatus.WAITLISTED)

    def test_withdrawal(self) -> None:
        _event, seat, occupant, waiting = self._granted()
        cancel_signup(occupant, actor=SYSTEM)
        self.assert_vacated(seat, waiting)

    def test_rejection(self) -> None:
        _event, seat, occupant, waiting = self._granted()
        reject_signup(occupant, actor=self.staff, reason="no")
        self.assert_vacated(seat, waiting)

    def test_demotion(self) -> None:
        _event, seat, occupant, waiting = self._granted()
        demote_to_waitlist(occupant, actor=self.staff, reason="later")
        self.assert_vacated(seat, waiting)
        self.assertEqual(self.fresh(occupant).status, SignupStatus.WAITLISTED)

    def test_switch_to_maybe(self) -> None:
        event, seat, occupant, waiting = self._granted()
        create_tentative_signup(event, occupant.user, actor=SYSTEM)
        self.assert_vacated(seat, waiting)


class HoldTests(SeatTestCase):
    def test_hold_counts_against_capacity_and_is_listed_apart(self) -> None:
        event = self.gated_event(roster("main", 3))
        first = self.rsvp(event, self.make_user())
        main = event_rosters(event)[0]
        seat = hold_seat(
            main, actor=self.staff, discord_id="1" * 18, note="Coach from last season"
        )
        self.assertEqual(seat.kind, SeatKind.HELD)
        self.assertEqual(seat.held_for_discord_id, "1" * 18)
        self.assertEqual(open_general_seats(event, main, first=True), 1)
        self.rsvp(event, self.make_user())
        third = self.rsvp(event, self.make_user())
        self.assertEqual(third.status, SignupStatus.WAITLISTED)

        view = roster_view(event).rosters[0]
        self.assertEqual([h.id for h in view.held], [seat.pk])
        self.assertEqual(view.seats, [])
        self.assertEqual(view.open_seats, 0)
        self.assertEqual(first.status, SignupStatus.APPROVED)

    def test_held_person_signing_up_is_not_seated_automatically(self) -> None:
        event = self.gated_event(roster("main", 1))
        seat = hold_seat(
            event_rosters(event)[0], actor=self.staff, discord_id=None, note="Bob"
        )
        bob = self.rsvp(event, self.make_user())
        self.assertEqual(bob.status, SignupStatus.WAITLISTED)
        grant_seat(seat, bob, actor=self.staff, reason="held for Bob")
        self.assertEqual(self.fresh(bob).status, SignupStatus.APPROVED)

    def test_hold_on_a_full_roster_is_refused(self) -> None:
        event = self.gated_event(roster("main", 1))
        self.rsvp(event, self.make_user())
        with self.assertRaisesMessage(SeatRefused, HOLD_FULL_MESSAGE):
            hold_seat(
                event_rosters(event)[0], actor=self.staff, discord_id=None, note="x"
            )

    def test_hold_needs_a_note(self) -> None:
        event = self.gated_event(roster("main", 2))
        with self.assertRaises(SeatRefused):
            hold_seat(
                event_rosters(event)[0], actor=self.staff, discord_id=None, note=" "
            )

    def test_cancel_hold_refills_the_freed_seat(self) -> None:
        event = self.gated_event(roster("main", 2))
        seat = hold_seat(
            event_rosters(event)[0], actor=self.staff, discord_id=None, note="x"
        )
        self.rsvp(event, self.make_user())
        waiting = self.rsvp(event, self.make_user())
        self.assertEqual(waiting.status, SignupStatus.WAITLISTED)
        cancel_hold(seat, actor=self.staff)
        self.assertFalse(EventRosterSeat.objects.filter(pk=seat.pk).exists())
        self.assertEqual(self.fresh(waiting).status, SignupStatus.APPROVED)

    def test_cancel_refusals(self) -> None:
        event, _seated, _waiting = self.full_event()
        with self.assertRaisesMessage(SeatRefused, NOT_HELD_MESSAGE):
            cancel_hold(self.seat(event), actor=self.staff)

        other = self.gated_event(roster("main", 3))
        member = self.rsvp(other, self.make_user())
        held = hold_seat(
            event_rosters(other)[0], actor=self.staff, discord_id=None, note="x"
        )
        grant_seat(held, member, actor=self.staff, reason="r")
        with self.assertRaisesMessage(SeatRefused, HOLD_FILLED_MESSAGE):
            cancel_hold(held, actor=self.staff)

    def test_materialize_keeps_held_seats(self) -> None:
        event = self.gated_event(roster("main", 3))
        seat = hold_seat(
            event_rosters(event)[0], actor=self.staff, discord_id=None, note="x"
        )
        Event.objects.filter(pk=event.pk).update(state=EventState.UPCOMING)
        event.refresh_from_db()
        event.roster_template = {"rosters": [roster("main", 4)]}
        event.save()
        materialize_rosters(event)
        self.assertTrue(EventRosterSeat.objects.filter(pk=seat.pk).exists())


class DefaultEventRegressionTests(SeatTestCase):
    def test_default_event_refill_runs_no_seat_vacate_query(self) -> None:
        event = self.make_event(max_players=1)
        seated = self.rsvp(event, self.make_user())
        waiting = self.rsvp(event, self.make_user())
        EventSignup.objects.filter(pk=seated.pk).update(status=SignupStatus.CANCELLED)
        with transaction.atomic(), CaptureQueriesContext(connection) as ctx:
            promoted = refill_event(event, cause=None)
        self.assertEqual([p.pk for p in promoted], [waiting.pk])
        seat_table = EventRosterSeat._meta.db_table
        self.assertEqual(
            sum(f'FROM "{seat_table}"' in q["sql"] for q in ctx.captured_queries),
            1,
        )


class TransferTests(SeatTestCase):
    def test_a_granted_seat_cannot_be_transferred(self) -> None:
        event = self.gated_event(CAPTAINS, allow_spot_transfer=True)
        occupant = self.rsvp(event, self.make_user())
        self.grant(self.seat(event), occupant)
        with self.assertRaises(SpotTransferRefused) as ctx:
            transfer_spot(self.fresh(occupant), self.make_user(), actor=self.staff)
        self.assertEqual(ctx.exception.code, "special_seat")


class AccountMergeTests(SeatTestCase):
    def merge(self, drop: EventSignup, keep: EventSignup) -> SignupLedgerEntry:
        merge_user_signups(drop.user, keep.user, actor=self.staff)
        return SignupLedgerEntry.objects.get(
            event=keep.event, action=SignupAction.ACCOUNT_MERGED
        )

    def test_seat_on_the_discarded_row_moves_to_the_kept_row(self) -> None:
        event, seated, waiting = self.full_event()
        seat = self.grant(self.seat(event), waiting[0])
        granted_at = seat.granted_at

        entry = self.merge(waiting[0], seated[0])

        seat.refresh_from_db()
        self.assertEqual(seat.signup_id, seated[0].pk)
        self.assertEqual(seat.granted_by_id, self.admin.pk)
        self.assertEqual(seat.granted_at, granted_at)
        self.assertFalse(EventSignup.objects.filter(pk=waiting[0].pk).exists())
        kept = self.fresh(seated[0])
        self.assertEqual(kept.status, SignupStatus.APPROVED)
        self.assertEqual(kept.placement, RosterPlacement.MAIN)
        self.assertEqual(self.fresh(waiting[1]).status, SignupStatus.APPROVED)
        self.assertEqual(entry.signup_id, kept.pk)
        self.assertEqual(
            entry.after["extra"],
            {
                "seat_id": seat.pk,
                "seat_kind": SeatKind.CAPTAIN,
                "roster_key": "main",
                "seat_carried": True,
            },
        )

    def test_seated_drop_row_keeps_its_seat(self) -> None:
        event, _seated, waiting = self.full_event()
        seat = self.grant(self.seat(event), waiting[0])

        self.merge(waiting[0], waiting[1])

        seat.refresh_from_db()
        self.assertEqual(seat.signup_id, waiting[0].pk)
        self.assertEqual(self.fresh(waiting[0]).user_id, waiting[1].user_id)
        self.assertEqual(seat.granted_by_id, self.admin.pk)

    def test_both_seated_keeps_the_kept_seat_and_vacates_the_other(self) -> None:
        event, _seated, waiting = self.full_event(
            roster("main", 4, seats=[{"kind": "captain", "count": 2}])
        )
        extra = self.rsvp(event, self.make_user())
        first, second = EventRosterSeat.objects.filter(
            roster__event=event, kind=SeatKind.CAPTAIN
        ).order_by("pk")
        self.grant(first, waiting[0])
        self.grant(second, waiting[1])

        entry = self.merge(waiting[0], waiting[1])

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertIsNone(first.signup_id)
        self.assertIsNone(first.granted_by_id)
        self.assertIsNone(first.granted_at)
        self.assertEqual(second.signup_id, waiting[1].pk)
        self.assertEqual(second.granted_by_id, self.admin.pk)
        self.assertEqual(self.fresh(extra).status, SignupStatus.WAITLISTED)
        self.assertEqual(
            entry.after["extra"],
            {
                "seat_id": first.pk,
                "seat_kind": SeatKind.CAPTAIN,
                "roster_key": "main",
                "seat_vacated": True,
            },
        )
