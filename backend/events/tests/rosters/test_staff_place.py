from collections.abc import Collection
from typing import Any
from unittest.mock import patch

from rest_framework.test import APIClient

from events.constants import (
    ActorRole,
    Commitment,
    EventState,
    MaybePlacement,
    RestrictedMemberPolicy,
    RosterPlacement,
    SignupAction,
    SignupCloseMode,
    SignupMeans,
    SignupStatus,
    StaffReasonPolicy,
)
from events.eligibility_contract.reasons import ReasonCode
from events.models import Event, EventRosterSeat, EventSignup, SignupLedgerEntry
from events.rosters.placement import (
    event_rosters,
    open_general_seats,
    sync_placement_from_status,
)
from events.rosters.seat_grant import SEAT_NOT_ON_ROSTER_MESSAGE
from events.rosters.seats import grant_seat
from events.rosters.staff import (
    NO_OPEN_SEAT_MESSAGE,
    NO_SEAT_SEATED_MESSAGE,
    NOT_PLACEABLE_MESSAGE,
    PlacementFacts,
    PlacementTarget,
    StaffPlacementResult,
    staff_place,
)
from events.signups.admission import NOT_ACCEPTING_MESSAGE
from events.signups.ledger import SignupActor
from events.signups.lifecycle import (
    approve_signup,
    cancel_signup,
    create_tentative_signup,
    staff_add_signup,
)
from events.signups.overrides import (
    OverrideReasonRequired,
    OverrideRequired,
    StaffReasonRequired,
)
from events.signups.reinstate import reinstate_signup
from events.tests.actors import SYSTEM
from events.tests.rosters.helpers import RosterTestCase, mmr_gate, roster
from org.conduct.eligibility import Tier
from org.models import MemberRsvpRestriction, OrgUser, OrgUserGameMmr
from org.settings_constants import ALL_CODES, StaffOverridePolicy
from tests.helpers.override_policy import set_org_override_policy

TWO = (roster("a", 1), roster("b", 1))
HIGH = roster("high", 1, [mmr_gate(min=4000)])
HIGH2 = roster("high", 2, [mmr_gate(min=4000)])
CAPTAIN = roster("main", 2, seats=[{"kind": "captain", "count": 1}])
FILL_MAYBE = {"maybe_placement": MaybePlacement.FILL_LIST}
CONDUCT = "events.eligibility.checks.conduct.conduct_tier"
NO_FACTS = PlacementFacts(None, None)

Snapshot = dict[int, tuple[Any, ...]]


class StaffPlaceCase(RosterTestCase):
    def setUp(self) -> None:
        super().setUp()
        notify = patch("events.discord.notify_signup_changed")
        notify.start()
        self.addCleanup(notify.stop)
        self.staff = SignupActor(
            user=self.admin, role=ActorRole.STAFF, means=SignupMeans.WEB
        )

    def place(
        self,
        signup: EventSignup,
        roster_key: str | None = None,
        list: str = "main",
        *,
        force_main: bool = False,
        reason: str = "",
        ack: Collection[str] = (),
        **kwargs: Any,
    ) -> StaffPlacementResult:
        return staff_place(
            signup,
            target=PlacementTarget(roster_key, list, force_main=force_main),  # type: ignore[arg-type]
            actor=self.staff,
            reason=reason,
            acknowledged=ack,
            facts=NO_FACTS,
            **kwargs,
        )

    def seated_on(self, event: Event, key: str) -> EventSignup:
        signup = self.rsvp(event, self.make_user())
        self.place(signup, key)
        return self.fresh(signup)

    def waiting_on(self, event: Event, key: str) -> EventSignup:
        signup = self.rsvp(event, self.make_user())
        result = self.place(signup, key)
        self.assertEqual(result.plan.placement, RosterPlacement.FILL)
        return self.fresh(signup)

    def snap(self, event: Event, exclude: int) -> Snapshot:
        seats = dict(
            EventRosterSeat.objects.filter(
                roster__event=event, signup__isnull=False
            ).values_list("signup_id", "pk")
        )
        rows = EventSignup.objects.filter(
            event=event,
            status__in=[
                SignupStatus.RSVP,
                SignupStatus.PENDING_APPROVAL,
                SignupStatus.APPROVED,
                SignupStatus.CONFIRMED,
            ],
        ).exclude(pk=exclude)
        return {
            s.pk: (s.status, s.roster_id, s.placement, seats.get(s.pk)) for s in rows
        }

    def assert_others_unchanged(
        self, event: Event, exclude: int, before: Snapshot
    ) -> None:
        after = self.snap(event, exclude)
        for pk, row in before.items():
            self.assertEqual(after.get(pk), row, f"signup {pk} was displaced")

    def staff_entries(self, signup: EventSignup) -> int:
        return SignupLedgerEntry.objects.filter(
            signup=signup, action=SignupAction.STAFF_PLACED
        ).count()

    def restrict(self, user: Any) -> None:
        MemberRsvpRestriction.objects.create(
            org_user=OrgUser.objects.get(user=user, organization=self.org),
            reason="Late cancels",
            created_by=self.admin,
        )

    def maybe(self, event: Event, user: Any) -> EventSignup:
        signup = create_tentative_signup(event, user, actor=SYSTEM)
        signup.refresh_from_db()
        return signup

    def key(self, event: Event, key: str) -> int:
        return next(r.pk for r in event_rosters(event) if r.key == key)


class OutcomeTests(StaffPlaceCase):
    def test_open_seat_main(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        self.assertEqual(held.placement, RosterPlacement.AWAITING_SORT)
        before = self.snap(event, held.pk)
        result = self.place(held, "a")
        row = self.fresh(held)
        self.assertTrue(result.plan.changed)
        self.assertEqual(
            (row.status, row.placement, row.roster_id, row.forced),
            (SignupStatus.APPROVED, RosterPlacement.MAIN, self.key(event, "a"), False),
        )
        self.assertTrue(row.placement_locked)
        self.assertTrue(row.staff_placed)
        self.assertEqual(self.staff_entries(held), 1)
        self.assert_others_unchanged(event, held.pk, before)

    def test_full_falls_back_to_fill_tier0_unlocked_and_promoted_in_line(
        self,
    ) -> None:
        event = self.gated_event(*TWO)
        seated = self.seated_on(event, "a")
        held = self.rsvp(event, self.make_user())
        later = self.rsvp(event, self.make_user())
        before = self.snap(event, held.pk)
        result = self.place(held, "a")
        self.assertTrue(result.plan.fallback)
        self.place(later, "a")
        row = self.fresh(held)
        self.assertEqual(
            (row.status, row.placement, row.roster_id, row.fill_tier),
            (SignupStatus.WAITLISTED, RosterPlacement.FILL, self.key(event, "a"), 0),
        )
        self.assertFalse(row.placement_locked)
        self.assertEqual(result.overridden, [])
        self.assert_others_unchanged(event, held.pk, before)
        cancel_signup(seated, actor=SYSTEM)
        self.assertEqual(self.fresh(held).placement, RosterPlacement.MAIN)
        self.assertEqual(self.fresh(later).status, SignupStatus.WAITLISTED)

    def test_awaiting_sort_to_full_second_roster_lands_on_that_roster(self) -> None:
        event = self.gated_event(*TWO)
        self.seated_on(event, "b")
        held = self.rsvp(event, self.make_user())
        before = self.snap(event, held.pk)
        self.place(held, "b")
        row = self.fresh(held)
        self.assertEqual(
            (row.placement, row.roster_id),
            (RosterPlacement.FILL, self.key(event, "b")),
        )
        self.assert_others_unchanged(event, held.pk, before)

    def test_restricted_maybe_only_fallback_stays_locked(self) -> None:
        event = self.gated_event(
            *TWO,
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY,
            **FILL_MAYBE,
        )
        seated = self.seated_on(event, "a")
        user = self.make_user()
        self.restrict(user)
        maybe = self.maybe(event, user)
        self.assertEqual(maybe.placement, RosterPlacement.AWAITING_SORT)
        before = self.snap(event, maybe.pk)
        result = self.place(maybe, "a")
        self.assertNotIn(ReasonCode.RSVP_RESTRICTED, result.overridden)
        self.assertEqual(result.overridden, [])
        row = self.fresh(maybe)
        self.assertEqual(
            (row.placement, row.roster_id, row.placement_locked),
            (RosterPlacement.FILL, self.key(event, "a"), True),
        )
        self.assert_others_unchanged(event, maybe.pk, before)
        cancel_signup(seated, actor=SYSTEM)
        self.assertEqual(self.fresh(maybe).status, SignupStatus.WAITLISTED)

    def test_seated_to_full_other_roster_refused_keeps_seat(self) -> None:
        event = self.gated_event(*TWO)
        mover = self.seated_on(event, "a")
        self.seated_on(event, "b")
        before = self.snap(event, mover.pk)
        with self.assertRaisesMessage(
            ValueError, NO_SEAT_SEATED_MESSAGE.format(roster="B")
        ):
            self.place(mover, "b")
        row = self.fresh(mover)
        self.assertEqual(
            (row.placement, row.roster_id),
            (RosterPlacement.MAIN, self.key(event, "a")),
        )
        self.assert_others_unchanged(event, mover.pk, before)

    def test_special_to_general_same_full_roster_refused(self) -> None:
        event = self.gated_event(CAPTAIN)
        self.rsvp(event, self.make_user())
        special = self.rsvp(event, self.make_user())
        seat = EventRosterSeat.objects.get(roster__event=event)
        grant_seat(seat, special, actor=self.staff, reason="captain")
        before = self.snap(event, special.pk)
        with self.assertRaisesMessage(
            ValueError, NO_SEAT_SEATED_MESSAGE.format(roster="Main")
        ):
            self.place(self.fresh(special), "main")
        seat.refresh_from_db()
        self.assertEqual(seat.signup_id, special.pk)
        self.assert_others_unchanged(event, special.pk, before)

    def test_seated_force_main_other_roster_forced_and_old_refilled(self) -> None:
        event = self.gated_event(*TWO)
        mover = self.seated_on(event, "a")
        self.seated_on(event, "b")
        waiting = self.waiting_on(event, "a")
        before = self.snap(event, mover.pk)
        result = self.place(mover, "b", force_main=True)
        row = self.fresh(mover)
        self.assertEqual(
            (row.placement, row.roster_id, row.forced),
            (RosterPlacement.MAIN, self.key(event, "b"), True),
        )
        self.assertEqual(result.overridden, ["over_capacity"])
        promoted = self.fresh(waiting)
        self.assertEqual(
            (promoted.placement, promoted.roster_id),
            (RosterPlacement.MAIN, self.key(event, "a")),
        )
        self.assert_others_unchanged(event, mover.pk, before)

    def test_fill_tier2_main_own_full_roster_noop(self) -> None:
        event = self.gated_event(HIGH)
        self.rsvp(event, self.member(4500))
        fill = self.rsvp(event, self.member(3000))
        self.assertEqual((fill.placement, fill.fill_tier), (RosterPlacement.FILL, 2))
        before = self.snap(event, fill.pk)
        result = self.place(fill)
        self.assertFalse(result.plan.changed)
        row = self.fresh(fill)
        self.assertEqual((row.placement, row.fill_tier), (RosterPlacement.FILL, 2))
        self.assertEqual(self.staff_entries(fill), 0)
        self.assert_others_unchanged(event, fill.pk, before)

    def test_fill_tier2_main_own_roster_open_seat_raises_gate_outside(self) -> None:
        event = self.gated_event(HIGH2)
        self.rsvp(event, self.member(4500))
        fill = self.rsvp(event, self.member(3000))
        self.assertEqual(fill.placement, RosterPlacement.FILL)
        before = self.snap(event, fill.pk)
        result = self.place(fill)
        self.assertEqual(result.overridden, ["gate_outside"])
        self.assertEqual(self.fresh(fill).placement, RosterPlacement.MAIN)
        self.assert_others_unchanged(event, fill.pk, before)

    def test_list_fill_locked_and_skipped_by_fill_open_seats(self) -> None:
        event = self.gated_event(*TWO)
        seated = self.seated_on(event, "a")
        held = self.rsvp(event, self.make_user())
        before = self.snap(event, held.pk)
        self.place(held, "a", "fill")
        row = self.fresh(held)
        self.assertEqual(
            (row.placement, row.fill_tier, row.placement_locked, row.staff_placed),
            (RosterPlacement.FILL, 0, True, True),
        )
        self.assert_others_unchanged(event, held.pk, before)
        cancel_signup(seated, actor=SYSTEM)
        self.assertEqual(self.fresh(held).status, SignupStatus.WAITLISTED)

    def test_list_fill_demotes_seated_and_refills(self) -> None:
        event = self.gated_event(*TWO)
        seated = self.seated_on(event, "a")
        waiting = self.waiting_on(event, "a")
        self.place(seated, "a", "fill")
        row = self.fresh(seated)
        self.assertEqual(
            (row.status, row.placement, row.placement_locked),
            (SignupStatus.WAITLISTED, RosterPlacement.FILL, True),
        )
        self.assertEqual(self.fresh(waiting).placement, RosterPlacement.MAIN)

    def test_force_main_full_sets_forced_and_over_capacity(self) -> None:
        event = self.gated_event(*TWO)
        self.seated_on(event, "a")
        held = self.rsvp(event, self.make_user())
        before = self.snap(event, held.pk)
        result = self.place(held, "a", force_main=True)
        row = self.fresh(held)
        self.assertEqual((row.placement, row.forced), (RosterPlacement.MAIN, True))
        self.assertEqual(result.overridden, ["over_capacity"])
        rosters = event_rosters(event)
        self.assertEqual(open_general_seats(event, rosters[0], first=True), 0)
        self.assert_others_unchanged(event, held.pk, before)

    def test_force_main_with_open_seat_not_forced(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        result = self.place(held, "a", force_main=True)
        self.assertFalse(self.fresh(held).forced)
        self.assertEqual(result.overridden, [])

    def test_noop_replace_writes_nothing(self) -> None:
        event = self.gated_event(*TWO)
        seated = self.seated_on(event, "a")
        set_org_override_policy(self.org, StaffOverridePolicy.CONFIRM)
        entries = SignupLedgerEntry.objects.filter(signup=seated).count()
        before = self.snap(event, seated.pk)
        result = self.place(seated, "a")
        self.assertFalse(result.plan.changed)
        self.assertEqual((result.overridden, result.prompted), ([], []))
        self.assertEqual(result.plan.violations, [])
        self.assertEqual(
            SignupLedgerEntry.objects.filter(signup=seated).count(), entries
        )
        self.assert_others_unchanged(event, seated.pk, before)

    def test_list_fill_twice_is_noop(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        self.place(held, "a", "fill")
        self.assertFalse(self.place(held, "a", "fill").plan.changed)
        self.assertEqual(self.staff_entries(held), 1)

    def test_main_other_roster_vacates_and_refills(self) -> None:
        event = self.gated_event(*TWO)
        mover = self.seated_on(event, "a")
        waiting = self.waiting_on(event, "a")
        before = self.snap(event, mover.pk)
        self.place(mover, "b")
        self.assertEqual(self.fresh(mover).roster_id, self.key(event, "b"))
        promoted = self.fresh(waiting)
        self.assertEqual(
            (promoted.placement, promoted.roster_id),
            (RosterPlacement.MAIN, self.key(event, "a")),
        )
        self.assert_others_unchanged(event, mover.pk, before)

    def test_open_seat_first_by_pk_max_players_lowered(self) -> None:
        event = self.make_event(max_players=2)
        self.rsvp(event, self.make_user())
        event_rosters(event)
        Event.objects.filter(pk=event.pk).update(max_players=1)
        late = self.rsvp(event, self.make_user())
        self.assertEqual(late.placement, RosterPlacement.FILL)
        result = self.place(late, force_main=True)
        self.assertTrue(result.plan.forced)
        self.assertEqual(result.overridden, ["over_capacity"])

    def test_place_waitlisted_main_gets_promotion_status(self) -> None:
        event = self.gated_event(*TWO, auto_approve=False)
        held = self.rsvp(event, self.make_user())
        self.place(held, "a")
        self.assertEqual(self.fresh(held).status, SignupStatus.RSVP)

    def test_sort_mmr_unverified_auto_approve_ends_pending_approval(self) -> None:
        event = self.gated_event(*TWO, require_mmr_verified=True)
        held = self.rsvp(event, self.make_user())
        self.assertEqual(held.status, SignupStatus.WAITLISTED)
        result = self.place(held, "a")
        self.assertEqual(result.overridden, [])
        row = self.fresh(held)
        self.assertEqual(
            (row.status, row.placement),
            (SignupStatus.PENDING_APPROVAL, RosterPlacement.MAIN),
        )

    def test_fallback_fill_not_staff_placed_and_promotion_evaluates_eligibility(
        self,
    ) -> None:
        event = self.gated_event(*TWO, require_mmr_verified=True)
        seated = self.seated_on(event, "a")
        held = self.rsvp(event, self.make_user())
        self.place(held, "a")
        self.assertFalse(self.fresh(held).staff_placed)
        cancel_signup(seated, actor=SYSTEM)
        row = self.fresh(held)
        self.assertEqual(
            (row.status, row.placement),
            (SignupStatus.PENDING_APPROVAL, RosterPlacement.MAIN),
        )

    def test_seated_maybe_keeps_commitment(self) -> None:
        event = self.gated_event(*TWO, **FILL_MAYBE)
        maybe = self.maybe(event, self.make_user())
        self.assertEqual(maybe.status, SignupStatus.WAITLISTED)
        result = self.place(maybe, "a")
        row = self.fresh(maybe)
        self.assertEqual(
            (row.placement, row.commitment), (RosterPlacement.MAIN, Commitment.MAYBE)
        )
        self.assertEqual(result.overridden, ["maybe_forced_main"])

    def test_roster_null_seat_holding_row_treated_as_first_roster(self) -> None:
        event = self.gated_event(*TWO)
        seated = self.seated_on(event, "a")
        EventSignup.objects.filter(pk=seated.pk).update(roster=None)
        self.assertFalse(self.place(self.fresh(seated), "a").plan.changed)
        self.assertIsNone(self.fresh(seated).roster_id)
        self.seated_on(event, "b")
        with self.assertRaisesMessage(
            ValueError, NO_SEAT_SEATED_MESSAGE.format(roster="B")
        ):
            self.place(self.fresh(seated), "b")


class CodeTests(StaffPlaceCase):
    def test_maybe_forced_main_code(self) -> None:
        event = self.gated_event(*TWO, **FILL_MAYBE)
        maybe = self.maybe(event, self.make_user())
        set_org_override_policy(
            self.org, StaffOverridePolicy.CONFIRM, ["maybe_forced_main"]
        )
        with self.assertRaises(OverrideRequired) as ctx:
            self.place(maybe, "a")
        self.assertEqual(
            [v.code for v in ctx.exception.violations], ["maybe_forced_main"]
        )
        self.assertEqual(ctx.exception.violations[0].rule, "maybe-on-fill")

    def test_over_capacity_only_when_forced_and_full(self) -> None:
        event = self.gated_event(*TWO)
        open_row = self.rsvp(event, self.make_user())
        self.assertEqual(self.place(open_row, "a", force_main=True).overridden, [])
        unforced = self.rsvp(event, self.make_user())
        self.assertEqual(self.place(unforced, "a").overridden, [])
        forced = self.rsvp(event, self.make_user())
        result = self.place(forced, "a", force_main=True)
        self.assertEqual(result.overridden, ["over_capacity"])
        self.assertEqual(
            result.plan.violations[0].message,
            "A is full (1 of 1); this seats a 2nd player",
        )

    def test_existing_row_conduct_block_prompts(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        with patch(CONDUCT, return_value=Tier.BLOCK):
            with self.assertRaises(OverrideRequired) as ctx:
                self.place(held, "a")
        self.assertEqual(
            [v.code for v in ctx.exception.violations],
            [ReasonCode.CONDUCT_BELOW_THRESHOLD],
        )
        self.assertFalse(ctx.exception.blocked)

    def test_existing_row_below_min_mmr_and_window_not_prompted(self) -> None:
        event = self.gated_event(*TWO, min_mmr=3000)
        user = self.member(reported=2000, medal="active")
        held = self.rsvp(event, user)
        result = self.place(held, "a")
        self.assertNotIn(ReasonCode.BELOW_MIN_MMR, result.overridden)
        self.assertEqual(self.fresh(held).placement, RosterPlacement.MAIN)

    def test_existing_maybe_row_restricted_maybe_only_no_rsvp_restricted(
        self,
    ) -> None:
        event = self.gated_event(
            *TWO,
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY,
            **FILL_MAYBE,
        )
        user = self.make_user()
        self.restrict(user)
        maybe = self.maybe(event, user)
        result = self.place(maybe, "a")
        self.assertEqual(result.overridden, ["maybe_forced_main"])

    def test_eligibility_none_collects_seating_only(self) -> None:
        event = self.gated_event(*TWO)
        self.seated_on(event, "a")
        held = self.rsvp(event, self.make_user())
        with patch(CONDUCT, return_value=Tier.BLOCK):
            result = self.place(held, "a", force_main=True, eligibility="none")
        self.assertEqual(result.overridden, ["over_capacity"])

    def test_staff_placed_row_skips_eligibility(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        EventSignup.objects.filter(pk=held.pk).update(staff_placed=True)
        with patch(CONDUCT, return_value=Tier.BLOCK):
            result = self.place(self.fresh(held), "a")
        self.assertEqual(result.overridden, [])


class PolicyTests(StaffPlaceCase):
    def gate_and_capacity(self) -> EventSignup:
        event = self.gated_event(
            roster("high", 1, [mmr_gate(min=4000)]), roster("x", 1)
        )
        self.seated_on(event, "high")
        return self.rsvp(event, self.member(3000))

    def test_silent_places_records_codes_and_reason(self) -> None:
        held = self.gate_and_capacity()
        self.place(held, "high", force_main=True, reason="Needed")
        entry = SignupLedgerEntry.objects.get(
            signup=held, action=SignupAction.STAFF_PLACED
        )
        self.assertEqual(entry.rules_overridden, ["gate_outside", "over_capacity"])
        self.assertEqual(entry.reason, "Needed")

    def test_confirm_409_names_codes(self) -> None:
        held = self.gate_and_capacity()
        set_org_override_policy(
            self.org, StaffOverridePolicy.CONFIRM, ["over_capacity", "gate_outside"]
        )
        with self.assertRaises(OverrideRequired) as ctx:
            self.place(held, "high", force_main=True)
        self.assertEqual(
            [v.code for v in ctx.exception.violations],
            ["gate_outside", "over_capacity"],
        )
        self.assertFalse(ctx.exception.blocked)

    def test_confirm_ack_and_reason_places(self) -> None:
        held = self.gate_and_capacity()
        set_org_override_policy(
            self.org, StaffOverridePolicy.CONFIRM, ["over_capacity", "gate_outside"]
        )
        result = self.place(
            held,
            "high",
            force_main=True,
            ack=["gate_outside", "over_capacity"],
            reason="Sub",
        )
        self.assertEqual(result.prompted, ["gate_outside", "over_capacity"])
        self.assertTrue(self.fresh(held).forced)

    def test_confirm_ack_without_reason_raises_reason_required(self) -> None:
        held = self.gate_and_capacity()
        set_org_override_policy(self.org, StaffOverridePolicy.CONFIRM)
        with self.assertRaises(OverrideReasonRequired):
            self.place(held, "high", force_main=True, ack=["over_capacity"])

    def test_block_raises_blocked(self) -> None:
        held = self.gate_and_capacity()
        set_org_override_policy(self.org, StaffOverridePolicy.BLOCK)
        with self.assertRaises(OverrideRequired) as ctx:
            self.place(held, "high", force_main=True)
        self.assertTrue(ctx.exception.blocked)

    def test_block_ignores_preacknowledged(self) -> None:
        held = self.gate_and_capacity()
        set_org_override_policy(self.org, StaffOverridePolicy.BLOCK)
        with self.assertRaises(OverrideRequired) as ctx:
            self.place(held, "high", force_main=True, ack=["over_capacity"], reason="x")
        self.assertTrue(ctx.exception.blocked)
        self.assertEqual(self.fresh(held).roster_id, held.roster_id)
        self.assertFalse(self.fresh(held).forced)

    def test_unticked_code_never_prompts(self) -> None:
        held = self.gate_and_capacity()
        set_org_override_policy(
            self.org, StaffOverridePolicy.BLOCK, ["maybe_forced_main"]
        )
        result = self.place(held, "high", force_main=True)
        self.assertEqual(result.overridden, ["gate_outside", "over_capacity"])
        self.assertEqual(result.prompted, [])

    def test_eligibility_prompts_under_silent_never_blocked(self) -> None:
        for policy in (StaffOverridePolicy.SILENT, StaffOverridePolicy.BLOCK):
            with self.subTest(policy):
                event = self.gated_event(*TWO)
                held = self.rsvp(event, self.make_user())
                set_org_override_policy(self.org, policy)
                with patch(CONDUCT, return_value=Tier.BLOCK):
                    with self.assertRaises(OverrideRequired) as ctx:
                        self.place(held, "a")
                self.assertFalse(ctx.exception.blocked)

    def test_new_code_after_ack_prompts_again(self) -> None:
        event = self.gated_event(HIGH2)
        self.rsvp(event, self.member(4500))
        fill = self.rsvp(event, self.member(3000))
        set_org_override_policy(
            self.org, StaffOverridePolicy.CONFIRM, ["gate_outside", "over_capacity"]
        )
        with self.assertRaises(OverrideRequired) as first:
            self.place(fill)
        self.assertEqual([v.code for v in first.exception.violations], ["gate_outside"])
        self.rsvp(event, self.member(4600))
        with self.assertRaises(OverrideRequired) as retry:
            self.place(fill, force_main=True, ack=["gate_outside"], reason="Sub")
        self.assertEqual(
            [v.code for v in retry.exception.violations], ["over_capacity"]
        )

    def test_409_rolls_back_everything(self) -> None:
        held = self.gate_and_capacity()
        set_org_override_policy(self.org, StaffOverridePolicy.CONFIRM)
        before = (held.status, held.roster_id, held.placement, held.forced)
        with self.assertRaises(OverrideRequired):
            self.place(held, "high", force_main=True)
        row = self.fresh(held)
        self.assertEqual((row.status, row.roster_id, row.placement, row.forced), before)
        self.assertEqual(self.staff_entries(held), 0)


class RefusalTests(StaffPlaceCase):
    def test_refused_wrong_state(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        Event.objects.filter(pk=event.pk).update(state=EventState.COMPLETED)
        with self.assertRaisesMessage(ValueError, NOT_ACCEPTING_MESSAGE):
            self.place(held, "a")

    def test_check_state_false_skips_state_refusal(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        Event.objects.filter(pk=event.pk).update(state=EventState.UPCOMING)
        with self.assertRaisesMessage(ValueError, NOT_ACCEPTING_MESSAGE):
            self.place(held, "a")
        self.place(held, "a", check_state=False)
        self.assertEqual(self.fresh(held).placement, RosterPlacement.MAIN)

    def test_refused_removed_row(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        cancel_signup(held, actor=SYSTEM)
        with self.assertRaisesMessage(ValueError, NOT_PLACEABLE_MESSAGE):
            self.place(self.fresh(held), "a")

    def test_refused_tentative_main_and_fill(self) -> None:
        event = self.gated_event(*TWO)
        tentative = self.maybe(event, self.make_user())
        self.assertEqual(tentative.status, SignupStatus.TENTATIVE)
        for target_list in ("main", "fill"):
            with self.subTest(target_list):
                with self.assertRaisesMessage(ValueError, NOT_PLACEABLE_MESSAGE):
                    self.place(tentative, "a", target_list)

    def test_refused_unknown_roster_key(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        with self.assertRaisesMessage(ValueError, "No roster 'zzz' on this event."):
            self.place(held, "zzz")

    def test_seat_list_without_seat_id_refused(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        with self.assertRaisesMessage(ValueError, SEAT_NOT_ON_ROSTER_MESSAGE):
            self.place(held, "a", "seat", reason="r")


class FlagAndLedgerTests(StaffPlaceCase):
    def test_staff_placed_and_lock_per_list(self) -> None:
        event = self.gated_event(*TWO)
        main = self.rsvp(event, self.make_user())
        self.place(main, "a")
        fill = self.rsvp(event, self.make_user())
        self.place(fill, "b", "fill")
        fallback = self.rsvp(event, self.make_user())
        self.place(fallback, "a")
        flags = [
            (self.fresh(s).staff_placed, self.fresh(s).placement_locked)
            for s in (main, fill, fallback)
        ]
        self.assertEqual(flags, [(True, True), (True, True), (False, False)])

    def test_sync_placement_from_status_leaves_staff_rows(self) -> None:
        event = self.gated_event(*TWO)
        main = self.rsvp(event, self.make_user())
        self.place(main, "a")
        fill = self.rsvp(event, self.make_user())
        self.place(fill, "b", "fill")
        for signup in (main, fill):
            self.assertEqual(sync_placement_from_status(self.fresh(signup), event), [])

    def test_ledger_staff_placed_extra_and_rules(self) -> None:
        event = self.gated_event(*TWO)
        self.seated_on(event, "a")
        held = self.rsvp(event, self.make_user())
        result = self.place(held, "a", force_main=True, reason="  Needed  ")
        entry = SignupLedgerEntry.objects.get(
            signup=held, action=SignupAction.STAFF_PLACED
        )
        self.assertEqual(
            entry.after["extra"],
            {
                "roster_key": "a",
                "list": "main",
                "seat_id": None,
                "force_main": True,
                "forced": True,
                "from_placement": "awaiting_sort",
                "from_roster_key": None,
                "placement": "main",
                "prompted": result.prompted,
            },
        )
        self.assertEqual(entry.rules_overridden, ["over_capacity"])
        self.assertEqual(entry.reason, "Needed")

    def test_staff_reason_policy_requires_reason(self) -> None:
        event = self.gated_event(*TWO, staff_reason_policy=StaffReasonPolicy.PLACEMENTS)
        held = self.rsvp(event, self.make_user())
        with self.assertRaises(StaffReasonRequired):
            self.place(held, "a")
        self.place(held, "a", reason="Sorted")
        self.assertEqual(self.fresh(held).placement, RosterPlacement.MAIN)


LOW = roster("low", 1, [mmr_gate(max=3000)])
HIGH_OPEN = roster("high", 2, [mmr_gate(min=4000)])


class ApproveViaStaffPlaceTests(StaffPlaceCase):
    def approve(self, signup: EventSignup, **kwargs: Any) -> EventSignup:
        return approve_signup(self.fresh(signup), actor=self.staff, **kwargs)

    def approved_entry(self, signup: EventSignup) -> SignupLedgerEntry:
        return SignupLedgerEntry.objects.filter(
            signup=signup, action=SignupAction.APPROVED
        ).latest("pk")

    def stored_mmr(self, user: Any) -> int:
        return OrgUserGameMmr.objects.get(
            org_user__user=user, org_user__organization=self.org
        ).mmr

    def distant_fill(self, **fields: Any) -> EventSignup:
        event = self.gated_event(HIGH2, **fields)
        row = self.rsvp(event, self.member(3600))
        self.assertEqual(
            (row.status, row.placement, row.fill_tier),
            (SignupStatus.WAITLISTED, RosterPlacement.FILL, 1),
        )
        return row

    def test_approve_null_roster_fill_row_uses_gate_roster_not_first(self) -> None:
        event = self.gated_event(LOW, HIGH_OPEN)
        row = self.rsvp(event, self.member(4500))
        EventSignup.objects.filter(pk=row.pk).update(
            status=SignupStatus.WAITLISTED,
            placement=RosterPlacement.FILL,
            roster=None,
            fill_tier=0,
            waitlist_position=1,
        )
        approved = self.approve(row)
        self.assertEqual(
            (approved.status, approved.placement, approved.roster_id),
            (SignupStatus.APPROVED, RosterPlacement.MAIN, self.key(event, "high")),
        )

    def test_approve_open_seat_only_on_first_roster_raises_no_open_seat(
        self,
    ) -> None:
        event = self.gated_event(LOW, HIGH)
        self.rsvp(event, self.member(4500))
        row = self.rsvp(event, self.member(4500))
        self.assertEqual(
            (row.placement, row.roster_id),
            (RosterPlacement.FILL, self.key(event, "high")),
        )
        self.assertEqual(
            open_general_seats(event, event_rosters(event)[0], first=True), 1
        )
        with self.assertRaisesMessage(ValueError, NO_OPEN_SEAT_MESSAGE):
            self.approve(row)
        self.assertEqual(self.fresh(row).status, SignupStatus.WAITLISTED)

    def test_approve_pending_on_exactly_full_roster_succeeds(self) -> None:
        event = self.make_event(max_players=1, require_mmr_verified=True)
        row = self.rsvp(event, self.make_user())
        self.assertEqual(row.status, SignupStatus.PENDING_APPROVAL)
        self.assertEqual(self.approve(row).status, SignupStatus.APPROVED)

    def test_approve_gate_distant_fill_row_prompts_gate(self) -> None:
        row = self.distant_fill()
        set_org_override_policy(self.org, StaffOverridePolicy.CONFIRM, ["gate_outside"])
        with self.assertRaises(OverrideRequired) as ctx:
            self.approve(row)
        self.assertEqual([v.code for v in ctx.exception.violations], ["gate_outside"])
        self.assertEqual(self.fresh(row).status, SignupStatus.WAITLISTED)
        approved = self.approve(row, acknowledged_codes=["gate_outside"], reason="Ok")
        self.assertEqual(approved.placement, RosterPlacement.MAIN)
        self.assertEqual(self.approved_entry(row).rules_overridden, ["gate_outside"])

    def test_approve_mmr_inside_gate_no_warning(self) -> None:
        row = self.distant_fill()
        set_org_override_policy(self.org, StaffOverridePolicy.CONFIRM, ["gate_outside"])
        approved = self.approve(row, mmr_override=4200)
        self.assertEqual(
            (approved.status, approved.placement),
            (SignupStatus.APPROVED, RosterPlacement.MAIN),
        )
        self.assertEqual(self.approved_entry(row).rules_overridden, [])
        self.assertEqual(self.stored_mmr(row.user), 4200)

    def test_approve_mmr_rolled_back_on_409(self) -> None:
        row = self.distant_fill()
        set_org_override_policy(self.org, StaffOverridePolicy.CONFIRM, ["gate_outside"])
        with self.assertRaises(OverrideRequired):
            self.approve(row, mmr_override=3700)
        self.assertEqual(self.stored_mmr(row.user), 3600)
        self.approve(
            row, mmr_override=3700, acknowledged_codes=["gate_outside"], reason="Ok"
        )
        self.assertEqual(self.stored_mmr(row.user), 3700)
        self.assertEqual(self.approved_entry(row).after["extra"]["mmr_override"], 3700)

    def test_approve_always_records_approved(self) -> None:
        event = self.make_event(auto_approve=False)
        row = self.rsvp(event, self.make_user())
        self.assertEqual(row.status, SignupStatus.RSVP)
        self.approve(row)
        self.assertEqual(
            SignupLedgerEntry.objects.filter(
                signup=row, action=SignupAction.APPROVED
            ).count(),
            1,
        )
        self.assertEqual(self.staff_entries(row), 0)
        filled = self.distant_fill()
        self.approve(filled)
        self.assertEqual(self.approved_entry(filled).after["extra"]["list"], "main")
        self.assertEqual(self.staff_entries(filled), 0)

    def test_admin_add_then_approve_no_409_on_manual_approval_confirm(self) -> None:
        event = self.make_event(auto_approve=False, min_mmr=3000)
        user = self.make_user()
        set_org_override_policy(self.org, StaffOverridePolicy.CONFIRM, list(ALL_CODES))
        with self.assertRaises(OverrideRequired) as ctx:
            staff_add_signup(event, user, actor=self.staff)
        codes = [v.code for v in ctx.exception.violations]
        signup = staff_add_signup(
            event, user, actor=self.staff, acknowledged_codes=codes, reason="Known"
        )
        self.assertTrue(signup.staff_placed)
        self.assertNotEqual(signup.status, SignupStatus.APPROVED)
        self.assertEqual(self.approve(signup).status, SignupStatus.APPROVED)

    def test_admin_add_full_event_fill_unlocked_then_promoted(self) -> None:
        event = self.make_event(max_players=1)
        seated = self.rsvp(event, self.make_user())
        added = staff_add_signup(event, self.make_user(), actor=self.staff)
        self.assertEqual(
            (added.status, added.placement, added.placement_locked),
            (SignupStatus.WAITLISTED, RosterPlacement.FILL, False),
        )
        cancel_signup(seated, actor=SYSTEM)
        self.assertEqual(self.fresh(added).placement, RosterPlacement.MAIN)

    def test_admin_add_main_locked(self) -> None:
        event = self.make_event()
        added = staff_add_signup(event, self.make_user(), actor=self.staff)
        row = self.fresh(added)
        self.assertEqual(row.placement, RosterPlacement.MAIN)
        self.assertTrue(row.placement_locked)
        self.assertTrue(row.staff_placed)

    def test_approve_api_ack_codes(self) -> None:
        row = self.distant_fill()
        set_org_override_policy(self.org, StaffOverridePolicy.CONFIRM, ["gate_outside"])
        client = APIClient()
        client.force_authenticate(self.admin)
        url = f"/api/events/signups/{row.pk}/approve/"
        response = client.post(url, {}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "override_required")
        self.assertEqual(
            [v["code"] for v in response.data["violations"]], ["gate_outside"]
        )
        response = client.post(
            url,
            {"acknowledged_codes": ["gate_outside"], "reason": "Covering"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], SignupStatus.APPROVED)

    def test_approve_in_upcoming_succeeds(self) -> None:
        event = self.make_event(auto_approve=False)
        row = self.rsvp(event, self.make_user())
        Event.objects.filter(pk=event.pk).update(state=EventState.UPCOMING)
        self.assertEqual(self.approve(row).status, SignupStatus.APPROVED)

    def test_approve_in_progress_close_mode_roll_call_succeeds(self) -> None:
        event = self.make_event(
            auto_approve=False, signup_close_mode=SignupCloseMode.ROLL_CALL
        )
        row = self.rsvp(event, self.make_user())
        Event.objects.filter(pk=event.pk).update(state=EventState.IN_PROGRESS)
        self.assertEqual(self.approve(row).status, SignupStatus.APPROVED)

    def test_approve_roster_null_pending_on_exactly_full_max_players_succeeds(
        self,
    ) -> None:
        event = self.make_event(max_players=1, require_mmr_verified=True)
        row = self.rsvp(event, self.make_user())
        EventSignup.objects.filter(pk=row.pk).update(roster=None)
        self.assertEqual(self.approve(row).status, SignupStatus.APPROVED)
        self.assertEqual(self.approved_entry(row).rules_overridden, [])

    def test_approve_roster_null_rsvp_single_roster_is_status_only(self) -> None:
        event = self.make_event(auto_approve=False)
        row = self.rsvp(event, self.make_user())
        EventSignup.objects.filter(pk=row.pk).update(roster=None)
        approved = self.approve(row)
        self.assertEqual(
            (approved.status, approved.placement, approved.roster_id),
            (SignupStatus.APPROVED, RosterPlacement.MAIN, event_rosters(event)[0].pk),
        )
        extra = self.approved_entry(row).after["extra"]
        self.assertEqual(extra["roster_key"], event_rosters(event)[0].key)
        self.assertEqual(self.approved_entry(row).rules_overridden, [])

    def test_approve_pending_blocking_reason_under_silent_no_prompt(self) -> None:
        event = self.make_event(require_mmr_verified=True)
        row = self.rsvp(event, self.make_user())
        self.assertEqual(row.status, SignupStatus.PENDING_APPROVAL)
        with patch(CONDUCT, return_value=Tier.BLOCK):
            approved = self.approve(row)
        self.assertEqual(approved.status, SignupStatus.APPROVED)
        self.assertEqual(self.approved_entry(row).rules_overridden, [])

    def test_approve_restricted_maybe_fill_row_no_rsvp_restricted(self) -> None:
        event = self.make_event(
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY, **FILL_MAYBE
        )
        user = self.make_user()
        self.restrict(user)
        maybe = self.maybe(event, user)
        self.assertEqual(
            (maybe.status, maybe.placement),
            (SignupStatus.WAITLISTED, RosterPlacement.FILL),
        )
        approved = self.approve(maybe)
        self.assertEqual(approved.status, SignupStatus.APPROVED)
        self.assertEqual(
            self.approved_entry(maybe).rules_overridden, ["maybe_forced_main"]
        )

    def test_approve_maybe_fill_row_with_open_seat_prompts_maybe_forced_main(
        self,
    ) -> None:
        event = self.make_event(**FILL_MAYBE)
        maybe = self.maybe(event, self.make_user())
        set_org_override_policy(
            self.org, StaffOverridePolicy.CONFIRM, ["maybe_forced_main"]
        )
        with self.assertRaises(OverrideRequired) as ctx:
            self.approve(maybe)
        self.assertEqual(
            [v.code for v in ctx.exception.violations], ["maybe_forced_main"]
        )
        self.assertEqual(self.fresh(maybe).status, SignupStatus.WAITLISTED)
        approved = self.approve(
            maybe, acknowledged_codes=["maybe_forced_main"], reason="Short"
        )
        self.assertEqual(
            (approved.status, approved.placement, approved.commitment),
            (SignupStatus.APPROVED, RosterPlacement.MAIN, Commitment.MAYBE),
        )

    def test_approve_does_not_set_staff_placed_and_reinstate_still_evaluates(
        self,
    ) -> None:
        event = self.make_event(require_mmr_verified=True)
        row = self.rsvp(event, self.make_user())
        approved = self.approve(row)
        self.assertFalse(approved.staff_placed)
        cancel_signup(approved, actor=SYSTEM)
        with patch(CONDUCT, return_value=Tier.BLOCK):
            back = reinstate_signup(self.fresh(row), actor=self.staff)
        self.assertEqual(back.status, SignupStatus.PENDING_APPROVAL)
