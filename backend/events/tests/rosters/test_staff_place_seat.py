from collections.abc import Collection
from typing import Any
from unittest.mock import MagicMock, patch

from discordbot.services.discord_members import GuildMemberRoles
from events.constants import (
    ActorRole,
    Commitment,
    MaybePlacement,
    RosterPlacement,
    SeatKind,
    SignupAction,
    SignupMeans,
    SignupStatus,
)
from events.models import Event, EventRosterSeat, EventSignup, SignupLedgerEntry
from events.rosters.materialize import ensure_rosters
from events.rosters.placement import event_rosters
from events.rosters.seat_grant import (
    SEAT_NOT_ON_ROSTER_MESSAGE,
    SEAT_TAKEN_MESSAGE,
    SeatRefused,
)
from events.rosters.staff import (
    PlacementFacts,
    PlacementTarget,
    StaffPlacementResult,
    seat_role_ids,
    staff_place,
)
from events.signups.ledger import SignupActor
from events.signups.lifecycle import create_tentative_signup
from events.signups.overrides import OverrideRequired
from events.tests.actors import SYSTEM
from events.tests.rosters.helpers import RosterTestCase, mmr_gate, roster
from org.settings_constants import StaffOverridePolicy
from tests.helpers.override_policy import set_org_override_policy

CAPTAIN = roster("main", 3, seats=[{"kind": "captain", "count": 1}])
TWO_CAPTAINS = (
    roster("a", 2, seats=[{"kind": "captain", "count": 1}]),
    roster("b", 2, seats=[{"kind": "captain", "count": 1}]),
)
GATED_CAPTAIN = roster(
    "main", 3, [mmr_gate(min=4000)], seats=[{"kind": "captain", "count": 1}]
)
NO_FACTS = PlacementFacts(None, None)
ROLE = "123456789012345678"
GUILD = "223456789012345678"
DISCORD_ID = "323456789012345678"
LOOKUP = "events.rosters.staff.get_member_role_ids"
ALL_SEATING = [
    "gate_outside",
    "gate_out_of_range",
    "special_seat_role_mismatch",
    "maybe_special_seat",
]


class SeatPlaceCase(RosterTestCase):
    def setUp(self) -> None:
        super().setUp()
        notify = patch("events.discord.notify_signup_changed")
        self.notify = notify.start()
        self.addCleanup(notify.stop)
        self.staff = SignupActor(
            user=self.admin, role=ActorRole.STAFF, means=SignupMeans.WEB
        )

    def seat_of(self, event: Event, kind: str = SeatKind.CAPTAIN) -> EventRosterSeat:
        ensure_rosters(event)
        return EventRosterSeat.objects.filter(roster__event=event, kind=kind).first()  # type: ignore[return-value]

    def grant(
        self,
        seat: EventRosterSeat,
        signup: EventSignup,
        *,
        key: str | None = None,
        facts: PlacementFacts = NO_FACTS,
        ack: Collection[str] = (),
        reason: str = "captain",
    ) -> StaffPlacementResult:
        return staff_place(
            signup,
            target=PlacementTarget(key or seat.roster.key, "seat", seat_id=seat.pk),
            actor=self.staff,
            reason=reason,
            acknowledged=ack,
            facts=facts,
            action=SignupAction.SEAT_GRANTED,
        )

    def codes(self, signup: EventSignup, seat: EventRosterSeat, **kw: Any) -> list[str]:
        with self.assertRaises(OverrideRequired) as caught:
            self.grant(seat, signup, **kw)
        return [v.code for v in caught.exception.violations]

    def confirm(self) -> None:
        set_org_override_policy(self.org, StaffOverridePolicy.CONFIRM, ALL_SEATING)

    def priority_seat(self, event: Event) -> EventRosterSeat:
        return EventRosterSeat.objects.create(
            roster=event_rosters(event)[0], kind=SeatKind.PRIORITY, role_id=ROLE
        )

    def fill_maybe(self, event: Event) -> EventSignup:
        signup = create_tentative_signup(event, self.make_user(), actor=SYSTEM)
        signup.refresh_from_db()
        self.assertEqual(
            (signup.status, signup.commitment),
            (SignupStatus.WAITLISTED, Commitment.MAYBE),
        )
        return signup


class SeatOutcomeTests(SeatPlaceCase):
    def test_seat_grant_main_locked_staff_placed(self) -> None:
        event = self.gated_event(CAPTAIN)
        held = self.rsvp(event, self.make_user())
        self.grant(self.seat_of(event), held)
        row = self.fresh(held)
        self.assertEqual(
            (row.status, row.placement, row.roster_id),
            (SignupStatus.APPROVED, RosterPlacement.MAIN, event_rosters(event)[0].pk),
        )
        self.assertTrue(row.placement_locked)
        self.assertTrue(row.staff_placed)
        self.assertFalse(row.forced)
        self.assertEqual(self.seat_of(event).signup_id, held.pk)

    def test_fill_maybe_into_non_maybe_seat_prompts_maybe_special_seat(self) -> None:
        event = self.gated_event(CAPTAIN, maybe_placement=MaybePlacement.FILL_LIST)
        self.confirm()
        maybe = self.fill_maybe(event)
        self.assertEqual(self.codes(maybe, self.seat_of(event)), ["maybe_special_seat"])
        self.assertIsNone(self.seat_of(event).signup_id)

    def test_tentative_into_non_maybe_seat_prompts(self) -> None:
        event = self.gated_event(CAPTAIN)
        self.confirm()
        maybe = create_tentative_signup(event, self.make_user(), actor=SYSTEM)
        self.assertEqual(self.codes(maybe, self.seat_of(event)), ["maybe_special_seat"])

    def test_tentative_into_maybe_allowed_seat_no_warning_becomes_approved(
        self,
    ) -> None:
        event = self.gated_event(CAPTAIN)
        self.confirm()
        seat = self.seat_of(event)
        seat.maybe_allowed = True
        seat.save(update_fields=["maybe_allowed"])
        maybe = create_tentative_signup(event, self.make_user(), actor=SYSTEM)
        result = self.grant(seat, maybe)
        self.assertEqual(result.prompted, [])
        self.assertEqual(self.fresh(maybe).status, SignupStatus.APPROVED)

    def test_role_mismatch_known(self) -> None:
        event = self.gated_event(CAPTAIN)
        self.confirm()
        held = self.rsvp(event, self.make_user())
        seat = self.priority_seat(event)
        with self.assertRaises(OverrideRequired) as caught:
            self.grant(seat, held, facts=PlacementFacts(None, frozenset({"9"})))
        (violation,) = caught.exception.violations
        self.assertEqual(violation.code, "special_seat_role_mismatch")
        self.assertTrue(violation.params["verified"])
        result = self.grant(seat, held, facts=PlacementFacts(None, frozenset({ROLE})))
        self.assertEqual(result.prompted, [])

    def test_role_unknown_verified_false(self) -> None:
        event = self.gated_event(CAPTAIN)
        self.confirm()
        held = self.rsvp(event, self.make_user())
        with self.assertRaises(OverrideRequired) as caught:
            self.grant(self.priority_seat(event), held)
        (violation,) = caught.exception.violations
        self.assertEqual(violation.code, "special_seat_role_mismatch")
        self.assertFalse(violation.params["verified"])

    def test_seat_taken_refused_never_displaces(self) -> None:
        event = self.gated_event(CAPTAIN)
        first = self.rsvp(event, self.make_user())
        second = self.rsvp(event, self.make_user())
        seat = self.seat_of(event)
        self.grant(seat, first)
        with self.assertRaisesMessage(SeatRefused, SEAT_TAKEN_MESSAGE):
            self.grant(seat, second)
        self.assertEqual(self.seat_of(event).signup_id, first.pk)

    def test_seat_not_on_roster_refused(self) -> None:
        event = self.gated_event(*TWO_CAPTAINS)
        held = self.rsvp(event, self.make_user())
        seat_b = EventRosterSeat.objects.get(roster__event=event, roster__key="b")
        with self.assertRaisesMessage(SeatRefused, SEAT_NOT_ON_ROSTER_MESSAGE):
            self.grant(seat_b, held, key="a")
        self.assertIsNone(self.fresh_seat(seat_b).signup_id)

    def test_foreign_seat_refused(self) -> None:
        event = self.gated_event(CAPTAIN)
        other = self.gated_event(CAPTAIN)
        held = self.rsvp(event, self.make_user())
        foreign = self.seat_of(other)
        with self.assertRaisesMessage(SeatRefused, SEAT_NOT_ON_ROSTER_MESSAGE):
            self.grant(foreign, held, key="main")
        self.assertIsNone(self.fresh_seat(foreign).signup_id)
        self.assertEqual(self.fresh(held).status, held.status)

    def test_seated_general_to_special_refills_old(self) -> None:
        event = self.gated_event(CAPTAIN)
        seated = [self.rsvp(event, self.make_user()) for _ in range(2)]
        waiting = self.rsvp(event, self.make_user())
        self.assertEqual(self.fresh(waiting).status, SignupStatus.WAITLISTED)
        self.grant(self.seat_of(event), seated[0])
        self.assertEqual(self.seat_of(event).signup_id, seated[0].pk)
        self.assertEqual(self.fresh(waiting).placement, RosterPlacement.MAIN)
        self.assertEqual(self.fresh(seated[1]).placement, RosterPlacement.MAIN)

    def test_gate_checked_when_moving_in_from_fill(self) -> None:
        event = self.gated_event(GATED_CAPTAIN)
        self.confirm()
        held = self.rsvp(event, self.make_user())
        self.assertIn(self.codes(held, self.seat_of(event))[0], ALL_SEATING[:2])

    def test_grant_writes_one_seat_granted_entry_with_rules(self) -> None:
        event = self.gated_event(CAPTAIN, maybe_placement=MaybePlacement.FILL_LIST)
        set_org_override_policy(self.org, StaffOverridePolicy.SILENT, ALL_SEATING)
        maybe = self.fill_maybe(event)
        with (
            patch("events.rosters.staff.refill_event") as refill,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.grant(self.seat_of(event), maybe)
        entries = SignupLedgerEntry.objects.filter(
            signup=maybe, action=SignupAction.SEAT_GRANTED
        )
        self.assertEqual(entries.count(), 1)
        entry = entries.get()
        self.assertEqual(entry.rules_overridden, ["maybe_special_seat"])
        self.assertEqual(entry.after["extra"]["seat_kind"], SeatKind.CAPTAIN)
        self.assertEqual(entry.after["extra"]["list"], "seat")
        refill.assert_not_called()
        self.assertEqual(self.notify.call_count, 1)

    def test_grant_from_general_seat_refills_once(self) -> None:
        event = self.gated_event(CAPTAIN)
        seated = self.rsvp(event, self.make_user())
        with patch("events.rosters.staff.refill_event") as refill:
            self.grant(self.seat_of(event), seated)
        refill.assert_called_once()

    def test_same_seat_again_is_noop(self) -> None:
        event = self.gated_event(CAPTAIN)
        held = self.rsvp(event, self.make_user())
        self.grant(self.seat_of(event), held)
        result = self.grant(self.seat_of(event), held)
        self.assertFalse(result.plan.changed)
        self.assertEqual(
            SignupLedgerEntry.objects.filter(
                signup=held, action=SignupAction.SEAT_GRANTED
            ).count(),
            1,
        )

    def fresh_seat(self, seat: EventRosterSeat) -> EventRosterSeat:
        seat.refresh_from_db()
        return seat


class SeatRoleIdsTests(SeatPlaceCase):
    def setUp(self) -> None:
        super().setUp()
        self.org.discord_server_id = GUILD
        self.org.save(update_fields=["discord_server_id"])
        self.event = self.gated_event(CAPTAIN)
        self.event.organization = self.org
        self.user = self.make_user()
        self.user.discordId = DISCORD_ID
        self.user.save(update_fields=["discordId"])
        self.seat = self.priority_seat(self.event)

    def test_role_ids_present_true_gives_roles(self) -> None:
        with patch(LOOKUP, return_value=GuildMemberRoles(True, frozenset({ROLE}))):
            self.assertEqual(
                seat_role_ids(self.event, self.user, self.seat), frozenset({ROLE})
            )

    def test_role_ids_present_false_is_empty_verified(self) -> None:
        with patch(LOOKUP, return_value=GuildMemberRoles(False, frozenset())):
            self.assertEqual(
                seat_role_ids(self.event, self.user, self.seat), frozenset()
            )

    def test_role_ids_no_discord_id_unverified(self) -> None:
        self.user.discordId = None
        with patch(LOOKUP) as lookup:
            self.assertIsNone(seat_role_ids(self.event, self.user, self.seat))
        lookup.assert_not_called()

    def test_role_ids_org_without_guild_unverified(self) -> None:
        self.org.discord_server_id = None
        with patch(LOOKUP) as lookup:
            self.assertIsNone(seat_role_ids(self.event, self.user, self.seat))
        lookup.assert_not_called()

    def test_role_ids_lookup_none_unverified(self) -> None:
        with patch(LOOKUP, return_value=None):
            self.assertIsNone(seat_role_ids(self.event, self.user, self.seat))

    def test_no_role_seat_skips_lookup(self) -> None:
        lookup = MagicMock()
        with patch(LOOKUP, lookup):
            self.assertIsNone(
                seat_role_ids(self.event, self.user, self.seat_of(self.event))
            )
        lookup.assert_not_called()
