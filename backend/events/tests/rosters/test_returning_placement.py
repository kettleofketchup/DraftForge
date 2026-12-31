from typing import Any
from unittest.mock import patch

from app.models import CustomUser
from events.constants import (
    ActorRole,
    Commitment,
    EventState,
    MaybePlacement,
    MultiRosterFit,
    RosterPlacement,
    SignupMeans,
    SignupStatus,
)
from events.models import Event, EventRoster, EventSignup
from events.signups.ledger import SignupActor
from events.signups.lifecycle import cancel_signup, create_tentative_signup
from events.signups.overrides import OverrideRequired
from events.signups.reinstate import reinstate_signup
from events.signups.void import void_withdrawal
from events.tests.actors import SYSTEM
from events.tests.rosters.helpers import RosterTestCase, mmr_gate, roster
from org.settings_constants import StaffOverridePolicy
from tests.helpers.override_policy import set_org_override_policy

LOW = roster("low", 1, [mmr_gate(min=2000, max=3999)])
HIGH = roster("high", 1, [mmr_gate(min=4000)])
OPEN_A = roster("a", 2)
OPEN_B = roster("b", 2)


def member_actor(user: CustomUser) -> SignupActor:
    return SignupActor(user=user, role=ActorRole.MEMBER, means=SignupMeans.WEB)


class ReturningCase(RosterTestCase):
    def removed(
        self, event: Event, user: CustomUser, *, commitment: str = Commitment.MAIN
    ) -> EventSignup:
        """A removed row with no withdrawal on record."""
        return EventSignup.objects.create(
            event=event,
            user=user,
            status=SignupStatus.CANCELLED,
            commitment=commitment,
        )

    def roster_pk(self, event: Event, key: str) -> int:
        return EventRoster.objects.get(event=event, key=key).pk

    def placed(self, signup: EventSignup) -> tuple[str, str, str, int | None]:
        row = self.fresh(signup)
        return (row.status, row.commitment, row.placement, row.roster_id)


@patch("events.discord.notify_signup_changed")
class ReinstateKeepsMaybeTests(ReturningCase):
    def test_separate_signups_open_returns_tentative(self, _n: Any) -> None:
        event = self.make_event(max_players=4)
        signup = self.removed(event, self.make_user(), commitment=Commitment.MAYBE)
        reinstate_signup(signup, actor=SYSTEM)
        self.assertEqual(
            self.placed(signup),
            (SignupStatus.TENTATIVE, Commitment.MAYBE, RosterPlacement.NONE, None),
        )
        self.assertIsNone(self.fresh(signup).waitlist_position)

    def test_separate_member_reinstate_after_cancel(self, _n: Any) -> None:
        event = self.make_event(max_players=4)
        user = self.make_user()
        signup = create_tentative_signup(event, user, actor=member_actor(user))
        cancel_signup(signup, actor=member_actor(user))
        reinstate_signup(
            self.fresh(signup), actor=member_actor(user), for_staff_placement=False
        )
        self.assertEqual(
            self.placed(signup),
            (SignupStatus.TENTATIVE, Commitment.MAYBE, RosterPlacement.NONE, None),
        )

    def test_fill_list_signups_open_returns_to_fill(self, _n: Any) -> None:
        event = self.make_event(max_players=4, maybe_placement=MaybePlacement.FILL_LIST)
        signup = self.removed(event, self.make_user(), commitment=Commitment.MAYBE)
        reinstate_signup(signup, actor=SYSTEM)
        self.assertEqual(
            self.placed(signup),
            (
                SignupStatus.WAITLISTED,
                Commitment.MAYBE,
                RosterPlacement.FILL,
                self.roster_pk(event, "main"),
            ),
        )
        self.assertEqual(self.fresh(signup).waitlist_position, 1)

    def test_separate_roll_call_returns_tentative(self, _n: Any) -> None:
        event = self.make_event(max_players=4, state=EventState.ROLL_CALL)
        signup = self.removed(event, self.make_user(), commitment=Commitment.MAYBE)
        reinstate_signup(signup, actor=SYSTEM)
        self.assertEqual(
            self.placed(signup),
            (SignupStatus.TENTATIVE, Commitment.MAYBE, RosterPlacement.NONE, None),
        )

    def test_fill_list_roll_call_returns_to_fill(self, _n: Any) -> None:
        event = self.make_event(
            max_players=4,
            state=EventState.ROLL_CALL,
            maybe_placement=MaybePlacement.FILL_LIST,
        )
        signup = self.removed(event, self.make_user(), commitment=Commitment.MAYBE)
        reinstate_signup(signup, actor=SYSTEM)
        self.assertEqual(
            self.placed(signup),
            (
                SignupStatus.WAITLISTED,
                Commitment.MAYBE,
                RosterPlacement.FILL,
                self.roster_pk(event, "main"),
            ),
        )

    def test_main_still_returns_main(self, _n: Any) -> None:
        event = self.make_event(max_players=4, maybe_placement=MaybePlacement.FILL_LIST)
        signup = self.removed(event, self.make_user())
        reinstate_signup(signup, actor=SYSTEM)
        self.assertEqual(
            self.placed(signup),
            (
                SignupStatus.APPROVED,
                Commitment.MAIN,
                RosterPlacement.MAIN,
                self.roster_pk(event, "main"),
            ),
        )


@patch("events.discord.notify_signup_changed")
class ReturningRosterTests(ReturningCase):
    def setUp(self) -> None:
        super().setUp()
        set_org_override_policy(
            self.org, StaffOverridePolicy.CONFIRM, ("over_capacity",)
        )

    def test_roll_call_reinstate_seats_on_gated_roster(self, _n: Any) -> None:
        event = self.gated_event(LOW, HIGH, state=EventState.ROLL_CALL)
        signup = self.removed(event, self.member(4500))
        reinstate_signup(signup, actor=SYSTEM)
        self.assertEqual(
            self.placed(signup),
            (
                SignupStatus.APPROVED,
                Commitment.MAIN,
                RosterPlacement.MAIN,
                self.roster_pk(event, "high"),
            ),
        )

    def test_roll_call_reinstate_multi_fit_awaits_sort(self, _n: Any) -> None:
        event = self.gated_event(OPEN_A, OPEN_B, state=EventState.ROLL_CALL)
        signup = self.removed(event, self.make_user())
        reinstate_signup(signup, actor=SYSTEM)
        self.assertEqual(
            self.placed(signup),
            (
                SignupStatus.WAITLISTED,
                Commitment.MAIN,
                RosterPlacement.AWAITING_SORT,
                None,
            ),
        )
        self.assertIsNone(self.fresh(signup).waitlist_position)

    def test_roll_call_reinstate_multi_fit_first_roster(self, _n: Any) -> None:
        event = self.gated_event(
            OPEN_A,
            OPEN_B,
            state=EventState.ROLL_CALL,
            multi_roster_fit=MultiRosterFit.FIRST_ROSTER,
        )
        signup = self.removed(event, self.make_user())
        reinstate_signup(signup, actor=SYSTEM)
        self.assertEqual(
            self.placed(signup),
            (
                SignupStatus.APPROVED,
                Commitment.MAIN,
                RosterPlacement.MAIN,
                self.roster_pk(event, "a"),
            ),
        )

    def test_void_checks_and_seats_the_gated_roster(self, _n: Any) -> None:
        event = self.gated_event(LOW, HIGH)
        self.rsvp(event, self.member(3000))
        signup = self.rsvp(event, self.member(4500))
        cancel_signup(signup, actor=SYSTEM)
        void_withdrawal(self.fresh(signup), actor=SYSTEM)
        self.assertEqual(
            self.placed(signup),
            (
                SignupStatus.APPROVED,
                Commitment.MAIN,
                RosterPlacement.MAIN,
                self.roster_pk(event, "high"),
            ),
        )

    def test_void_over_capacity_on_full_gated_roster(self, _n: Any) -> None:
        event = self.gated_event(LOW, HIGH)
        signup = self.rsvp(event, self.member(4500))
        cancel_signup(signup, actor=SYSTEM)
        self.rsvp(event, self.member(4600))
        with self.assertRaises(OverrideRequired) as ctx:
            void_withdrawal(self.fresh(signup), actor=SYSTEM)
        self.assertEqual([v.code for v in ctx.exception.violations], ["over_capacity"])
        self.assertEqual(self.fresh(signup).status, SignupStatus.CANCELLED)

    def test_void_multi_fit_awaits_sort(self, _n: Any) -> None:
        event = self.gated_event(OPEN_A, OPEN_B)
        signup = self.rsvp(event, self.make_user())
        self.assertEqual(signup.placement, RosterPlacement.AWAITING_SORT)
        type(signup).objects.filter(pk=signup.pk).update(
            status=SignupStatus.APPROVED,
            placement=RosterPlacement.MAIN,
            roster_id=self.roster_pk(event, "b"),
        )
        cancel_signup(self.fresh(signup), actor=SYSTEM)
        void_withdrawal(self.fresh(signup), actor=SYSTEM)
        self.assertEqual(
            self.placed(signup),
            (
                SignupStatus.WAITLISTED,
                Commitment.MAIN,
                RosterPlacement.AWAITING_SORT,
                None,
            ),
        )
