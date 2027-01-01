from typing import Any
from unittest.mock import patch

from rest_framework.test import APIClient

from app.models import CustomUser
from events.constants import (
    RosterPlacement,
    SeatKind,
    SignupAction,
    SignupStatus,
    StaffReasonPolicy,
)
from events.models import Event, EventRosterSeat, EventSignup, SignupLedgerEntry
from events.rosters.materialize import ensure_rosters
from events.rosters.placement import event_rosters
from events.tests.rosters.helpers import RosterTestCase, mmr_gate, roster
from org.models import Organization
from org.settings_constants import StaffOverridePolicy
from tests.helpers.override_policy import set_org_override_policy

TWO = (roster("a", 1), roster("b", 1))
CAPTAIN = roster("main", 2, seats=[{"kind": "captain", "count": 1}])
GATED = (roster("high", 1, [mmr_gate(min=4000)]), roster("x", 1))


class StaffPlaceApiTests(RosterTestCase):
    def setUp(self) -> None:
        super().setUp()
        notify = patch("events.discord.notify_signup_changed")
        notify.start()
        self.addCleanup(notify.stop)
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

    def url(self, signup: EventSignup) -> str:
        return f"/api/events/signups/{signup.pk}/place/"

    def post(self, signup: EventSignup, body: dict[str, Any]) -> Any:
        return self.client.post(self.url(signup), body, format="json")

    def roster_pk(self, event: Event, key: str) -> int:
        return next(r.pk for r in event_rosters(event) if r.key == key)

    def placed_count(self, signup: EventSignup) -> int:
        return SignupLedgerEntry.objects.filter(
            signup=signup, action=SignupAction.STAFF_PLACED
        ).count()

    def gate_and_capacity(self) -> EventSignup:
        event = self.gated_event(*GATED)
        seated = self.rsvp(event, self.make_user())
        self.assertEqual(
            self.post(seated, {"roster_key": "high", "list": "main"}).status_code, 200
        )
        return self.rsvp(event, self.member(3000))

    def test_place_main_200_serializer_shape(self) -> None:
        event = self.gated_event(*TWO)
        self.rsvp(event, self.make_user())
        held = self.rsvp(event, self.make_user())
        response = self.post(held, {"roster_key": "b", "list": "main"})
        self.assertEqual(response.status_code, 200, response.content)
        body: dict[str, Any] = response.json()
        self.assertEqual(body["id"], held.pk)
        self.assertEqual(body["roster"], self.roster_pk(event, "b"))
        self.assertEqual(body["placement"], RosterPlacement.MAIN)
        self.assertIn("fill_tier", body)
        self.assertTrue(body["placement_locked"])
        self.assertFalse(body["forced"])
        self.assertEqual(self.placed_count(held), 1)

    def test_place_fill_200(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        response = self.post(held, {"roster_key": "a", "list": "fill"})
        self.assertEqual(response.status_code, 200, response.content)
        body: dict[str, Any] = response.json()
        self.assertEqual(body["roster"], self.roster_pk(event, "a"))
        self.assertEqual(body["placement"], RosterPlacement.FILL)
        self.assertTrue(body["placement_locked"])

    def test_place_seat_200(self) -> None:
        event = self.gated_event(CAPTAIN)
        self.rsvp(event, self.make_user())
        waiting = self.rsvp(event, self.make_user())
        captain = EventRosterSeat.objects.get(
            roster__event=event, kind=SeatKind.CAPTAIN
        )
        response = self.post(
            waiting,
            {
                "roster_key": "main",
                "list": "seat",
                "seat_id": captain.pk,
                "reason": "Captain pick",
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["status"], SignupStatus.APPROVED)
        self.assertEqual(
            EventRosterSeat.objects.get(pk=captain.pk).signup_id, waiting.pk
        )

    def test_place_twice_second_is_noop(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        body = {"roster_key": "b", "list": "main"}
        first = self.post(held, body)
        second = self.post(held, body)
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(second.json()["roster"], first.json()["roster"])
        self.assertEqual(self.placed_count(held), 1)

    def test_place_confirm_409_body(self) -> None:
        held = self.gate_and_capacity()
        set_org_override_policy(
            self.org, StaffOverridePolicy.CONFIRM, ["over_capacity", "gate_outside"]
        )
        response = self.post(
            held, {"roster_key": "high", "list": "main", "force_main": True}
        )
        self.assertEqual(response.status_code, 409, response.content)
        body: dict[str, Any] = response.json()
        self.assertEqual(body["code"], "override_required")
        self.assertFalse(body["blocked"])
        self.assertEqual(
            [v["code"] for v in body["violations"]], ["gate_outside", "over_capacity"]
        )
        self.assertEqual(self.placed_count(held), 0)

    def test_place_confirm_ack_and_reason_200(self) -> None:
        held = self.gate_and_capacity()
        set_org_override_policy(
            self.org, StaffOverridePolicy.CONFIRM, ["over_capacity", "gate_outside"]
        )
        response = self.post(
            held,
            {
                "roster_key": "high",
                "list": "main",
                "force_main": True,
                "reason": "Sub",
                "acknowledged_codes": ["gate_outside", "over_capacity"],
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["forced"])

    def test_place_block_409_blocked_true(self) -> None:
        held = self.gate_and_capacity()
        set_org_override_policy(self.org, StaffOverridePolicy.BLOCK)
        response = self.post(
            held,
            {
                "roster_key": "high",
                "list": "main",
                "force_main": True,
                "reason": "x",
                "acknowledged_codes": ["over_capacity"],
            },
        )
        self.assertEqual(response.status_code, 409, response.content)
        body: dict[str, Any] = response.json()
        self.assertEqual(body["code"], "override_required")
        self.assertTrue(body["blocked"])
        self.assertFalse(EventSignup.objects.get(pk=held.pk).forced)

    def test_place_schema_combinations_400(self) -> None:
        event = self.gated_event(CAPTAIN)
        held = self.rsvp(event, self.make_user())
        captain = EventRosterSeat.objects.get(
            roster__event=event, kind=SeatKind.CAPTAIN
        )
        bodies: list[dict[str, Any]] = [
            {"roster_key": "main", "list": "main", "seat_id": captain.pk},
            {"roster_key": "main", "list": "fill", "force_main": True},
            {"roster_key": "main", "list": "seat", "reason": "r"},
            {
                "roster_key": "main",
                "list": "seat",
                "seat_id": captain.pk,
                "force_main": True,
                "reason": "r",
            },
            {"roster_key": "main", "list": "main", "bogus": 1},
            {"roster_key": "Main!", "list": "main"},
            {"roster_key": "main", "list": "bench"},
            {"list": "main"},
            {"roster_key": "main", "list": "main", "reason": "r" * 2001},
            {"roster_key": "main", "list": "main", "acknowledged_codes": ["x" * 65]},
            {
                "roster_key": "main",
                "list": "main",
                "acknowledged_codes": ["gate_outside"] * 101,
            },
        ]
        for body in bodies:
            with self.subTest(body=body):
                response = self.post(held, body)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn("error", response.json())
        self.assertIsNone(EventRosterSeat.objects.get(pk=captain.pk).signup_id)
        self.assertEqual(self.placed_count(held), 0)

    def test_place_override_reason_required_400(self) -> None:
        held = self.gate_and_capacity()
        set_org_override_policy(self.org, StaffOverridePolicy.CONFIRM)
        response = self.post(
            held,
            {
                "roster_key": "high",
                "list": "main",
                "force_main": True,
                "acknowledged_codes": ["over_capacity"],
            },
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json(), {"code": "override_reason_required"})

    def test_place_staff_reason_required_400(self) -> None:
        event = self.gated_event(*TWO, staff_reason_policy=StaffReasonPolicy.PLACEMENTS)
        held = self.rsvp(event, self.make_user())
        response = self.post(held, {"roster_key": "a", "list": "main"})
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json(), {"error": "reason_required"})
        self.assertEqual(self.placed_count(held), 0)

    def test_place_foreign_roster_key_400(self) -> None:
        event = self.gated_event(*TWO)
        ensure_rosters(self.gated_event(roster("zz", 3)))
        held = self.rsvp(event, self.make_user())
        response = self.post(held, {"roster_key": "zz", "list": "main"})
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("No roster 'zz'", response.json()["error"])
        self.assertEqual(self.placed_count(held), 0)

    def test_place_foreign_seat_400(self) -> None:
        event = self.gated_event(CAPTAIN)
        other = self.gated_event(CAPTAIN)
        held = self.rsvp(event, self.make_user())
        ensure_rosters(other)
        foreign = EventRosterSeat.objects.get(
            roster__event=other, kind=SeatKind.CAPTAIN
        )
        response = self.post(
            held,
            {
                "roster_key": "main",
                "list": "seat",
                "seat_id": foreign.pk,
                "reason": "r",
            },
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIsNone(EventRosterSeat.objects.get(pk=foreign.pk).signup_id)

    def test_place_member_403(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.user)
        self.client.force_authenticate(user=self.user)
        response = self.post(held, {"roster_key": "a", "list": "main"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.placed_count(held), 0)

    def test_place_anonymous_403(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        self.client.force_authenticate(user=None)
        response = self.post(held, {"roster_key": "a", "list": "main"})
        self.assertEqual(response.status_code, 403)

    def test_place_other_org_staff_403(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        outsider = CustomUser.objects.create_user(
            username="other_org_owner", password="testpass"
        )
        other = Organization.objects.create(name="Other Org", owner=outsider)
        other.staff.add(outsider)
        self.client.force_authenticate(user=outsider)
        response = self.post(held, {"roster_key": "a", "list": "main"})
        self.assertEqual(response.status_code, 403)

    def test_place_403_before_parsing(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        self.client.force_authenticate(user=self.unrelated_user)
        response = self.post(held, {"list": "bench", "bogus": True})
        self.assertEqual(response.status_code, 403)

    def test_place_404(self) -> None:
        response = self.client.post(
            "/api/events/signups/999999/place/",
            {"roster_key": "a", "list": "main"},
            format="json",
        )
        self.assertEqual(response.status_code, 404)

    def test_place_409_no_member_data_for_non_staff(self) -> None:
        held = self.gate_and_capacity()
        set_org_override_policy(
            self.org, StaffOverridePolicy.CONFIRM, ["over_capacity", "gate_outside"]
        )
        self.client.force_authenticate(user=held.user)
        response = self.post(
            held, {"roster_key": "high", "list": "main", "force_main": True}
        )
        self.assertEqual(response.status_code, 403)
        self.assertNotIn(b"violations", response.content)
        self.assertNotIn(b"3,000", response.content)

    def test_place_seat_role_lookup_only_for_role_seat(self) -> None:
        event = self.gated_event(*TWO)
        held = self.rsvp(event, self.make_user())
        with patch("events.rosters.staff.get_member_role_ids") as lookup:
            response = self.post(held, {"roster_key": "a", "list": "main"})
        self.assertEqual(response.status_code, 200, response.content)
        lookup.assert_not_called()
