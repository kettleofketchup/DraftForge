from typing import Any
from unittest.mock import patch

from django.db import transaction

from events.constants import (
    ActorRole,
    Commitment,
    MaybePlacement,
    PreCullPromotion,
    RestrictedMemberPolicy,
    RosterPlacement,
    SeatKind,
    SignupAction,
    SignupMeans,
    SignupStatus,
)
from events.discord.embeds import build_announcement_v2
from events.discord.handlers import FILL_LIST_MAYBE_MESSAGE, handle_tentative_button
from events.discord.state import load_signups_for_embed
from events.exceptions import SpotTransferRefused
from events.models import Event, EventRosterSeat, EventSignup, SignupLedgerEntry
from events.rosters.maybe import may_take_special_seat
from events.rosters.placement import event_rosters, fill_open_seats
from events.signups.admission import SignupRefused
from events.signups.ledger import SignupActor
from events.signups.lifecycle import (
    cancel_signup,
    create_tentative_signup,
    decline_signup,
    staff_add_signup,
)
from events.signups.transfer import transfer_spot
from events.tests.actors import SYSTEM
from events.tests.rosters.helpers import RosterTestCase, mmr_gate, roster
from org.models import MemberRsvpRestriction, OrgUser

FILL = {"maybe_placement": MaybePlacement.FILL_LIST}
GATED = roster("high", 2, [mmr_gate(min=4000)])


class MaybeCase(RosterTestCase):
    def maybe(self, event: Event, user: Any) -> EventSignup:
        signup = create_tentative_signup(event, user, actor=SYSTEM)
        signup.refresh_from_db()
        return signup

    def rows(self, event: Event, user: Any) -> int:
        return EventSignup.objects.filter(event=event, user=user).count()

    def state(self, signup: EventSignup) -> tuple[str, str, str]:
        fresh = self.fresh(signup)
        return (fresh.status, fresh.commitment, fresh.placement)


@patch("events.discord.notify_signup_changed")
class SeparateModeTests(MaybeCase):
    def test_separate_keeps_maybe_off_every_list(self, _n: Any) -> None:
        event = self.make_event(max_players=2)
        signup = self.maybe(event, self.make_user())
        self.assertEqual(event.maybe_placement, MaybePlacement.SEPARATE)
        self.assertEqual(
            (signup.status, signup.commitment, signup.placement, signup.roster_id),
            (SignupStatus.TENTATIVE, Commitment.MAYBE, RosterPlacement.NONE, None),
        )
        self.assertIsNone(signup.waitlist_position)

    def test_separate_main_to_maybe_still_tentative(self, _n: Any) -> None:
        event = self.make_event(max_players=1)
        seated = self.rsvp(event, self.make_user())
        waiting = self.rsvp(event, self.make_user())
        self.maybe(event, seated.user)
        self.assertEqual(
            self.state(seated),
            (SignupStatus.TENTATIVE, Commitment.MAYBE, RosterPlacement.NONE),
        )
        self.assertEqual(self.fresh(waiting).placement, RosterPlacement.MAIN)


@patch("events.discord.notify_signup_changed")
class FillListPlacementTests(MaybeCase):
    def test_maybe_joins_fill_list_even_with_open_seat(self, _n: Any) -> None:
        event = self.make_event(max_players=2, **FILL)
        signup = self.maybe(event, self.make_user())
        self.assertEqual(
            (signup.status, signup.commitment, signup.placement, signup.fill_tier),
            (SignupStatus.WAITLISTED, Commitment.MAYBE, RosterPlacement.FILL, 0),
        )
        self.assertEqual(signup.roster_id, event_rosters(event)[0].pk)
        self.assertEqual(signup.waitlist_position, 1)

    def test_maybe_lands_at_its_gate_tier(self, _n: Any) -> None:
        event = self.gated_event(GATED, **FILL)
        signup = self.maybe(event, self.member(3600))
        self.assertEqual(
            (signup.status, signup.placement, signup.fill_tier),
            (SignupStatus.WAITLISTED, RosterPlacement.FILL, 1),
        )

    def test_maybe_out_of_range_is_held(self, _n: Any) -> None:
        event = self.gated_event(GATED, **FILL)
        signup = self.maybe(event, self.member(100))
        self.assertEqual(signup.placement, RosterPlacement.OUT_OF_RANGE)

    def test_second_maybe_is_a_duplicate(self, _n: Any) -> None:
        event = self.make_event(max_players=2, **FILL)
        user = self.make_user()
        self.maybe(event, user)
        with self.assertRaisesMessage(SignupRefused, "Already signed up as a Maybe"):
            create_tentative_signup(event, user, actor=SYSTEM)

    def test_decline_withdraws_the_fill_maybe(self, _n: Any) -> None:
        event = self.make_event(max_players=2, **FILL)
        signup = self.maybe(event, self.make_user())
        decline_signup(event, signup.user, actor=SYSTEM)
        fresh = self.fresh(signup)
        self.assertEqual(fresh.status, SignupStatus.CANCELLED)
        self.assertEqual(fresh.placement, RosterPlacement.NONE)


@patch("events.discord.notify_signup_changed")
class FillListSwitchTests(MaybeCase):
    def test_seated_main_to_maybe_keeps_row_and_refills(self, _n: Any) -> None:
        event = self.make_event(max_players=1, **FILL)
        seated = self.rsvp(event, self.make_user())
        waiting = self.rsvp(event, self.make_user())
        switched = self.maybe(event, seated.user)
        self.assertEqual(switched.pk, seated.pk)
        self.assertEqual(self.rows(event, seated.user), 1)
        self.assertEqual(
            self.state(seated),
            (SignupStatus.WAITLISTED, Commitment.MAYBE, RosterPlacement.FILL),
        )
        self.assertEqual(self.fresh(waiting).placement, RosterPlacement.MAIN)
        self.assertTrue(
            SignupLedgerEntry.objects.filter(
                signup=seated, action=SignupAction.SWITCHED_COMMITMENT
            ).exists()
        )

    def test_released_seat_is_not_handed_back_to_the_switcher(self, _n: Any) -> None:
        event = self.make_event(max_players=1, **FILL)
        seated = self.rsvp(event, self.make_user())
        self.maybe(event, seated.user)
        self.assertEqual(self.fresh(seated).status, SignupStatus.WAITLISTED)

    def test_waitlisted_main_to_maybe_keeps_its_place(self, _n: Any) -> None:
        event = self.make_event(max_players=1, **FILL)
        self.rsvp(event, self.make_user())
        waiting = self.rsvp(event, self.make_user())
        EventSignup.objects.filter(pk=waiting.pk).update(placement_locked=True)
        before = self.fresh(waiting)
        switched = self.maybe(event, waiting.user)
        self.assertEqual(switched.pk, waiting.pk)
        self.assertEqual(
            (switched.status, switched.commitment, switched.placement),
            (SignupStatus.WAITLISTED, Commitment.MAYBE, RosterPlacement.FILL),
        )
        self.assertEqual(switched.waitlist_position, before.waitlist_position)
        self.assertTrue(switched.placement_locked)

    def test_maybe_to_main_reruns_placement(self, _n: Any) -> None:
        event = self.make_event(max_players=2, **FILL)
        maybe = self.maybe(event, self.make_user())
        main = self.rsvp(event, maybe.user)
        self.assertEqual(main.pk, maybe.pk)
        self.assertEqual(
            (main.status, main.commitment, main.placement),
            (SignupStatus.APPROVED, Commitment.MAIN, RosterPlacement.MAIN),
        )
        self.assertEqual(
            SignupLedgerEntry.objects.filter(signup=main)
            .order_by("-pk")
            .values_list("action", flat=True)
            .first(),
            SignupAction.SWITCHED_COMMITMENT,
        )

    def test_maybe_to_main_without_seat_stays_on_fill(self, _n: Any) -> None:
        event = self.make_event(max_players=1, **FILL)
        self.rsvp(event, self.make_user())
        maybe = self.maybe(event, self.make_user())
        main = self.rsvp(event, maybe.user)
        self.assertEqual(
            (main.status, main.commitment, main.placement),
            (SignupStatus.WAITLISTED, Commitment.MAIN, RosterPlacement.FILL),
        )

    def test_seated_maybe_commits_in_place(self, _n: Any) -> None:
        event = self.make_event(max_players=1, **FILL)
        seated = self.rsvp(event, self.make_user())
        maybe = self.maybe(event, self.make_user())
        cancel_signup(seated, actor=SYSTEM)
        promoted = self.fresh(maybe)
        self.assertEqual(
            (promoted.status, promoted.commitment, promoted.placement),
            (SignupStatus.APPROVED, Commitment.MAYBE, RosterPlacement.MAIN),
        )
        committed = self.rsvp(event, maybe.user)
        self.assertEqual(
            (committed.status, committed.commitment, committed.placement),
            (SignupStatus.APPROVED, Commitment.MAIN, RosterPlacement.MAIN),
        )
        self.assertEqual(
            SignupLedgerEntry.objects.filter(signup=committed)
            .order_by("-pk")
            .values_list("action", flat=True)
            .first(),
            SignupAction.SWITCHED_COMMITMENT,
        )

    def test_staff_add_returns_the_fill_maybe(self, _n: Any) -> None:
        event = self.make_event(max_players=2, **FILL)
        maybe = self.maybe(event, self.make_user())
        added = staff_add_signup(event, maybe.user, actor=SYSTEM)
        self.assertEqual(added.pk, maybe.pk)
        self.assertEqual(
            (added.commitment, added.placement), (Commitment.MAIN, RosterPlacement.MAIN)
        )


@patch("events.signups.transfer.notify_mark_interested")
@patch("events.signups.transfer.notify_signup_changed")
class FillListTransferTests(MaybeCase):
    def test_handing_over_a_fill_maybe_keeps_it_maybe(self, *_m: Any) -> None:
        event = self.make_event(max_players=1, allow_spot_transfer=True, **FILL)
        with patch("events.discord.notify_signup_changed"):
            self.rsvp(event, self.make_user())
            giver = self.maybe(event, self.make_user())
        staff = SignupActor(
            user=self.admin, role=ActorRole.STAFF, means=SignupMeans.WEB
        )
        recipient = self.make_user()
        transfer_spot(giver, recipient, actor=staff, reason="cover")
        got = EventSignup.objects.get(event=event, user=recipient)
        self.assertEqual(
            (got.status, got.commitment, got.placement),
            (SignupStatus.WAITLISTED, Commitment.MAYBE, RosterPlacement.FILL),
        )

    def test_swap_needs_matching_commitment(self, *_m: Any) -> None:
        event = self.make_event(max_players=1, allow_spot_transfer=True, **FILL)
        with patch("events.discord.notify_signup_changed"):
            self.rsvp(event, self.make_user())
            giver = self.maybe(event, self.make_user())
            main = self.rsvp(event, self.make_user())
        staff = SignupActor(
            user=self.admin, role=ActorRole.STAFF, means=SignupMeans.WEB
        )
        with self.assertRaises(SpotTransferRefused) as caught:
            transfer_spot(giver, main.user, actor=staff, reason="cover")
        self.assertEqual(caught.exception.code, "commitment_mismatch")


@patch("events.discord.notify_signup_changed")
class FillListPromotionTests(MaybeCase):
    def _line(self, **fields: Any) -> tuple[Event, EventSignup, EventSignup]:
        event = self.make_event(max_players=1, **FILL, **fields)
        seated = self.rsvp(event, self.make_user())
        maybe = self.maybe(event, self.make_user())
        main = self.rsvp(event, self.make_user())
        cancel_signup(seated, actor=SYSTEM)
        return event, maybe, main

    def test_line_order_promotes_the_maybe_first(self, _n: Any) -> None:
        _event, maybe, main = self._line()
        self.assertEqual(self.fresh(maybe).placement, RosterPlacement.MAIN)
        self.assertEqual(self.fresh(main).status, SignupStatus.WAITLISTED)

    def test_main_tier0_only_skips_maybe_pre_cull(self, _n: Any) -> None:
        event, maybe, main = self._line(
            pre_cull_promotion=PreCullPromotion.MAIN_TIER0_ONLY
        )
        self.assertEqual(self.fresh(main).placement, RosterPlacement.MAIN)
        self.assertEqual(self.fresh(maybe).status, SignupStatus.WAITLISTED)

        Event.objects.filter(pk=event.pk).update(max_players=2)
        with transaction.atomic():
            promoted = fill_open_seats(event_rosters(event)[0], phase="post_cull")
        self.assertEqual([p.pk for p in promoted], [maybe.pk])
        self.assertEqual(self.fresh(maybe).commitment, Commitment.MAYBE)


@patch("events.discord.notify_signup_changed")
class RestrictedMaybeTests(MaybeCase):
    def test_maybe_only_member_is_never_promoted(self, _n: Any) -> None:
        event = self.make_event(
            max_players=1,
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY,
            **FILL,
        )
        seated = self.rsvp(event, self.make_user())
        user = self.make_user()
        MemberRsvpRestriction.objects.create(
            org_user=OrgUser.objects.get(user=user, organization=self.org),
            reason="Late cancels",
            created_by=self.admin,
        )
        maybe = self.maybe(event, user)
        self.assertTrue(maybe.placement_locked)
        main = self.rsvp(event, self.make_user())
        cancel_signup(seated, actor=SYSTEM)
        self.assertEqual(self.fresh(maybe).status, SignupStatus.WAITLISTED)
        self.assertEqual(self.fresh(main).placement, RosterPlacement.MAIN)


class SpecialSeatTests(MaybeCase):
    def test_maybe_needs_a_maybe_allowed_seat(self) -> None:
        event = self.make_event(max_players=4, **FILL)
        rosters = event_rosters(event)
        seat = EventRosterSeat(roster=rosters[0], kind=SeatKind.CAPTAIN)
        main = EventSignup(event=event, commitment=Commitment.MAIN)
        maybe = EventSignup(event=event, commitment=Commitment.MAYBE)
        for kind in SeatKind.values:
            seat.kind = kind
            seat.maybe_allowed = False
            with self.subTest(kind):
                self.assertTrue(may_take_special_seat(main, seat))
                self.assertFalse(may_take_special_seat(maybe, seat))
                seat.maybe_allowed = True
                self.assertTrue(may_take_special_seat(maybe, seat))

    @patch("events.discord.notify_signup_changed")
    def test_switch_to_maybe_gives_up_the_special_seat(self, _n: Any) -> None:
        event = self.make_event(max_players=4, **FILL)
        seated = self.rsvp(event, self.make_user())
        seat = EventRosterSeat.objects.create(
            roster=event_rosters(event)[0],
            kind=SeatKind.CAPTAIN,
            maybe_allowed=True,
            signup=seated,
        )
        self.maybe(event, seated.user)
        seat.refresh_from_db()
        self.assertIsNone(seat.signup_id)


DISCORD_ID = "300000000000005210"


@patch("events.discord.notify_signup_changed")
class DiscordTentativeTests(MaybeCase):
    def _click(self, event: Event) -> dict[str, Any]:
        return handle_tentative_button(event.pk, DISCORD_ID, "maybe_clicker")

    def test_separate_reply_unchanged(self, _n: Any) -> None:
        event = self.make_event(max_players=2)
        result = self._click(event)
        self.assertEqual(result["action"], "tentative")
        self.assertEqual(result["message"], "Signed up as a Maybe.")
        self.assertNotIn("fill_list", result)
        signup = EventSignup.objects.get(event=event, user__discordId=DISCORD_ID)
        self.assertEqual(signup.status, SignupStatus.TENTATIVE)

    def test_fill_list_reply_says_fill_list(self, _n: Any) -> None:
        event = self.make_event(max_players=2, **FILL)
        result = self._click(event)
        self.assertEqual(result["action"], "tentative")
        self.assertTrue(result["fill_list"])
        self.assertEqual(result["message"], FILL_LIST_MAYBE_MESSAGE)
        signup = EventSignup.objects.get(event=event, user__discordId=DISCORD_ID)
        self.assertEqual(
            (signup.status, signup.placement),
            (SignupStatus.WAITLISTED, RosterPlacement.FILL),
        )

    def test_fill_list_second_click_is_already_tentative(self, _n: Any) -> None:
        event = self.make_event(max_players=2, **FILL)
        self._click(event)
        self.assertEqual(self._click(event)["action"], "already_tentative")


@patch("events.discord.notify_signup_changed")
class MaybeEmbedTests(MaybeCase):
    def _fields(self, event: Event) -> list[dict[str, Any]]:
        rows = load_signups_for_embed(event.pk)
        return build_announcement_v2(event, signups=rows)["embeds"][1]["fields"]

    def _named(self, name: str, mmr: int | None = None) -> Any:
        user = self.member(mmr) if mmr is not None else self.make_user()
        user.nickname = name
        user.save()
        return user

    def test_fill_list_marks_maybe_rows_and_hides_tentative(self, _n: Any) -> None:
        event = self.gated_event(roster("high", 1, [mmr_gate(min=4000)]), **FILL)
        self.rsvp(event, self._named("seated", 4500))
        self.maybe(event, self._named("maybe_t0", 4200))
        self.maybe(event, self._named("maybe_t1", 3600))
        self.rsvp(event, self._named("main_t0", 4300))
        fields = self._fields(event)
        names = [f["name"] for f in fields]
        self.assertFalse(any(n.startswith("\u2753 Maybe") for n in names))
        waitlist = next(f for f in fields if f["name"].startswith("\U0001f4cb"))
        self.assertEqual(
            waitlist["value"].splitlines(),
            [
                "> 1. maybe_t0 *(Maybe)*",
                "> 2. main_t0",
                "> 3. maybe_t1 *(tier 1, Maybe)*",
            ],
        )

    def test_separate_keeps_tentative_field(self, _n: Any) -> None:
        event = self.make_event(max_players=2)
        self.maybe(event, self._named("maybe"))
        fields = self._fields(event)
        tentative = next(f for f in fields if f["name"].startswith("\u2753"))
        self.assertEqual(tentative["name"], "\u2753 Maybe (1)")
