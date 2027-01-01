from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone

from app.models import CustomUser
from events.constants import (
    Commitment,
    RestrictedMemberPolicy,
    SeatKind,
    SignupCloseMode,
)
from events.eligibility_contract.reasons import ReasonCode
from events.models import Event, EventRoster, EventRosterSeat
from events.rosters.materialize import materialize_rosters
from events.rosters.violations import (
    SEATING_CODES,
    gate_violation,
    maybe_forced_main_violation,
    maybe_special_seat_violation,
    over_capacity_violation,
    role_mismatch_violation,
)
from events.signups.placement import placement_violations
from events.tests.rosters.helpers import RosterTestCase, mmr_gate, roster
from org.conduct.eligibility import Tier
from org.models import MemberRsvpRestriction, OrgUser
from org.models_profiles import PlayerDotaProfile
from org.settings_constants import ALL_CODES

ROLE = "123456789012345678"


class ViolationTestCase(RosterTestCase):
    def built(self, *rosters: dict[str, object]) -> Event:
        event = self.gated_event(*rosters)
        materialize_rosters(event)
        return event


class SeatingCodesTests(RosterTestCase):
    def test_codes_equal_all_codes(self) -> None:
        self.assertEqual(set(SEATING_CODES), set(ALL_CODES))
        self.assertEqual(len(SEATING_CODES), len(set(SEATING_CODES)))


class GateViolationTests(ViolationTestCase):
    def upper(self, *gates: dict[str, object], key: str = "upper") -> EventRoster:
        event = self.built(roster(key, 5, gates=list(gates)))
        return event.rosters.get(key=key)

    def test_gate_outside_below(self) -> None:
        user = self.member(reported=2400)
        target = self.upper(
            mmr_gate(min=3000, band_size=500, metric="dota_mmr_reported")
        )
        violation = gate_violation(self.org.pk, user.pk, target)
        assert violation is not None
        self.assertEqual(violation.code, "gate_outside")
        self.assertEqual(violation.rule, "roster-gate")
        self.assertEqual(violation.category, "seating")
        self.assertFalse(violation.blocking)
        for part in ("2,400", "Upper", "3,000", "below"):
            self.assertIn(part, violation.message)
        self.assertEqual(
            violation.params,
            violation.params
            | {
                "roster_key": "upper",
                "roster_name": "Upper",
                "metric": "dota_mmr_reported",
                "value": 2400,
                "min": 3000,
                "max": None,
                "distance": 2,
            },
        )

    def test_gate_outside_above(self) -> None:
        user = self.member(3250)
        target = self.upper(mmr_gate(max=2400), key="lower")
        violation = gate_violation(self.org.pk, user.pk, target)
        assert violation is not None
        self.assertEqual(violation.code, "gate_outside")
        self.assertIn("above", violation.message)
        self.assertIn("Lower", violation.message)
        self.assertIn("2,400", violation.message)
        self.assertIn("3,250", violation.message)

    def test_gate_out_of_range_beyond_bands(self) -> None:
        user = self.member(1200)
        target = self.upper(mmr_gate(min=3000, max=3400))
        violation = gate_violation(self.org.pk, user.pk, target)
        assert violation is not None
        self.assertEqual(violation.code, "gate_out_of_range")
        self.assertEqual(violation.rule, "roster-gate")
        self.assertIn("1,200", violation.message)
        self.assertIn("3,000\u20133,400", violation.message)
        self.assertIsNone(violation.params["distance"])

    def test_gate_out_of_range_missing_value(self) -> None:
        user = self.member()
        target = self.upper(mmr_gate(min=3000, on_missing="out_of_range"))
        violation = gate_violation(self.org.pk, user.pk, target)
        assert violation is not None
        self.assertEqual(violation.code, "gate_out_of_range")
        self.assertIsNone(violation.params["value"])
        self.assertTrue(violation.message.startswith("No "))
        self.assertIn("Upper", violation.message)

    def test_two_gates_one_code_worst_wins(self) -> None:
        user = self.member(1200, reported=2700)
        target = self.upper(
            mmr_gate(min=3000, metric="dota_mmr_reported"),
            mmr_gate(min=3000, band_count=2),
        )
        violation = gate_violation(self.org.pk, user.pk, target)
        assert violation is not None
        self.assertEqual(violation.code, "gate_out_of_range")
        self.assertEqual(violation.params["metric"], "dota_mmr_verified")

    def test_worst_outside_gate_is_named(self) -> None:
        user = self.member(2100, reported=2700)
        target = self.upper(
            mmr_gate(min=3000, metric="dota_mmr_reported"),
            mmr_gate(min=3000, band_count=2),
        )
        violation = gate_violation(self.org.pk, user.pk, target)
        assert violation is not None
        self.assertEqual(violation.code, "gate_outside")
        self.assertEqual(violation.params["metric"], "dota_mmr_verified")
        self.assertEqual(violation.params["distance"], 2)

    def test_inside_gate_none(self) -> None:
        user = self.member(3100)
        target = self.upper(mmr_gate(min=3000))
        self.assertIsNone(gate_violation(self.org.pk, user.pk, target))

    def test_ungated_roster_none(self) -> None:
        user = self.member()
        self.assertIsNone(gate_violation(self.org.pk, user.pk, self.upper()))

    def test_custom_unit_in_message(self) -> None:
        user = self.member(2400)
        target = self.upper({**mmr_gate(min=3000), "unit": "pts"})
        violation = gate_violation(self.org.pk, user.pk, target)
        assert violation is not None
        self.assertIn("2,400 pts", violation.message)
        self.assertEqual(violation.params["unit"], "pts")


class CapacityViolationTests(RosterTestCase):
    def test_over_capacity_message(self) -> None:
        target = EventRoster(key="upper", name="Upper", capacity=5)
        violation = over_capacity_violation(target, capacity=5, seated=5)
        self.assertEqual(violation.code, "over_capacity")
        self.assertEqual(violation.rule, "capacity")
        self.assertEqual(violation.category, "seating")
        self.assertEqual(
            violation.message, "Upper is full (5 of 5); this seats a 6th player"
        )
        self.assertEqual(
            violation.params, {"roster_key": "upper", "capacity": 5, "seated": 5}
        )

    def test_ordinals(self) -> None:
        target = EventRoster(key="upper", name="Upper")
        for seated, word in ((0, "1st"), (1, "2nd"), (2, "3rd"), (10, "11th")):
            with self.subTest(seated=seated):
                message = over_capacity_violation(
                    target, capacity=seated, seated=seated
                ).message
                self.assertTrue(message.endswith(f"seats a {word} player"))


class SeatViolationTests(ViolationTestCase):
    def priority_seat(self, *, maybe_allowed: bool = False) -> EventRosterSeat:
        event = self.built(
            roster(
                "main",
                5,
                seats=[
                    {
                        "kind": "priority",
                        "count": 1,
                        "role_id": ROLE,
                        "maybe_allowed": maybe_allowed,
                    }
                ],
            )
        )
        return EventRosterSeat.objects.get(roster__event=event, kind=SeatKind.PRIORITY)

    def plain_seat(self) -> EventRosterSeat:
        event = self.built(roster("main", 5, seats=[{"kind": "reserved", "count": 1}]))
        return EventRosterSeat.objects.get(roster__event=event, kind=SeatKind.RESERVED)

    def test_role_mismatch_known_missing(self) -> None:
        seat = self.priority_seat()
        violation = role_mismatch_violation(seat, frozenset({"999"}))
        assert violation is not None
        self.assertEqual(violation.code, "special_seat_role_mismatch")
        self.assertEqual(violation.rule, "special-seat-role")
        self.assertEqual(violation.category, "seating")
        self.assertIn("Priority", violation.message)
        self.assertEqual(
            violation.params, {"seat_id": seat.pk, "role_id": ROLE, "verified": True}
        )

    def test_role_mismatch_unknown_roles(self) -> None:
        seat = self.priority_seat()
        violation = role_mismatch_violation(seat, None)
        assert violation is not None
        self.assertEqual(violation.code, "special_seat_role_mismatch")
        self.assertFalse(violation.params["verified"])
        self.assertTrue(violation.message.startswith("Couldn't confirm"))

    def test_role_present_none(self) -> None:
        seat = self.priority_seat()
        self.assertIsNone(role_mismatch_violation(seat, frozenset({ROLE, "1"})))

    def test_no_role_seat_none(self) -> None:
        seat = self.plain_seat()
        self.assertIsNone(role_mismatch_violation(seat, None))
        self.assertIsNone(role_mismatch_violation(seat, frozenset()))

    def test_maybe_codes_rules(self) -> None:
        seat = self.priority_seat()
        special = maybe_special_seat_violation(seat)
        self.assertEqual(special.code, "maybe_special_seat")
        self.assertEqual(special.rule, "maybe-no-special-seat")
        self.assertEqual(special.category, "seating")
        self.assertEqual(special.params, {"seat_id": seat.pk})
        forced = maybe_forced_main_violation(seat.roster)
        self.assertEqual(forced.code, "maybe_forced_main")
        self.assertEqual(forced.rule, "maybe-on-fill")
        self.assertEqual(forced.category, "seating")
        self.assertEqual(forced.params, {"roster_key": "main"})
        for violation in (special, forced):
            self.assertIn("Maybe", violation.message)
            self.assertNotIn("Tentative", violation.message)
            self.assertNotIn("tentative", violation.message)


class PlacementViolationFlagsTests(RosterTestCase):
    def below_min(self) -> CustomUser:
        user = self.member()
        profile = PlayerDotaProfile.objects.create(
            org_user=OrgUser.objects.get(user=user, organization=self.org)
        )
        profile.declare_rank("active")
        profile.mmr = 2000
        profile.save()
        return user

    def codes(self, **kwargs: object) -> list[str]:
        return [v.code for v in placement_violations(**kwargs)]  # type: ignore[arg-type]

    def test_placement_violations_existing_row_flags(self) -> None:
        event = self.make_event(
            min_mmr=3000,
            signup_close_mode=SignupCloseMode.START,
        )
        user = self.below_min()
        after_close = event.scheduled_at + timedelta(minutes=1)
        with patch(
            "events.eligibility.checks.conduct.conduct_tier",
            return_value=Tier.BLOCK,
        ):
            full = self.codes(event=event, user=user, actor=None, now=after_close)
            existing = self.codes(
                event=event,
                user=user,
                actor=None,
                now=after_close,
                include_approval=False,
                include_window=False,
            )
        self.assertIn(ReasonCode.BELOW_MIN_MMR, full)
        self.assertIn(ReasonCode.SIGNUP_WINDOW_CLOSED, full)
        self.assertIn(ReasonCode.CONDUCT_BELOW_THRESHOLD, full)
        self.assertEqual(existing, [ReasonCode.CONDUCT_BELOW_THRESHOLD])

    def test_placement_violations_intent_maybe_skips_rsvp_restricted(self) -> None:
        event = self.make_event(
            restricted_member_policy=RestrictedMemberPolicy.MAYBE_ONLY
        )
        user = self.make_user()
        MemberRsvpRestriction.objects.create(
            org_user=OrgUser.objects.get(user=user, organization=self.org),
            reason="Repeated late cancels",
            created_by=self.admin,
        )
        now = timezone.now()
        main = self.codes(
            event=event, user=user, actor=None, now=now, intent=Commitment.MAIN
        )
        maybe = self.codes(
            event=event, user=user, actor=None, now=now, intent=Commitment.MAYBE
        )
        self.assertIn(ReasonCode.RSVP_RESTRICTED, main)
        self.assertNotIn(ReasonCode.RSVP_RESTRICTED, maybe)
