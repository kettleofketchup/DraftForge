from typing import Any
from unittest.mock import patch

from rest_framework.test import APIClient

from events.constants import SeatKind, SignupAction, SignupStatus
from events.models import Event, EventRosterSeat, EventSignup, SignupLedgerEntry
from events.rosters.placement import event_rosters
from events.signups.lifecycle import create_tentative_signup
from events.tests.actors import SYSTEM
from events.tests.rosters.helpers import RosterTestCase, roster
from org.settings_constants import StaffOverridePolicy
from tests.helpers.override_policy import set_org_override_policy

TEMPLATE = roster("main", 3, seats=[{"kind": "captain", "count": 1}])


class SeatApiTests(RosterTestCase):
    def setUp(self) -> None:
        super().setUp()
        notify = patch("events.discord.notify_signup_changed")
        notify.start()
        self.addCleanup(notify.stop)
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)
        self.event = self.gated_event(TEMPLATE)
        self.seated = self.rsvp(self.event, self.make_user())
        self.waiting = [self.rsvp(self.event, self.make_user()) for _ in range(2)]
        self.captain = EventRosterSeat.objects.get(
            roster__event=self.event, kind=SeatKind.CAPTAIN
        )

    def url(self, seat: EventRosterSeat, verb: str = "") -> str:
        tail = f"{verb}/" if verb else ""
        return f"/api/events/roster-seats/{seat.pk}/{tail}"

    def hold_url(self, event: Event, key: str = "main") -> str:
        return f"/api/events/{event.pk}/rosters/{key}/seats/"

    def as_outsider(self) -> None:
        self.client.force_authenticate(user=self.unrelated_user)

    def test_grant(self) -> None:
        target = self.waiting[1]
        response = self.client.post(
            self.url(self.captain, "grant"),
            {"signup_id": target.pk, "reason": "Captain pick"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        body: dict[str, Any] = response.json()
        self.assertEqual(body["seat"]["signup"], target.pk)
        self.assertEqual(body["seat"]["granted_by"], self.admin.pk)
        self.assertEqual(body["signup"]["status"], SignupStatus.APPROVED)
        self.assertEqual(
            SignupLedgerEntry.objects.get(action=SignupAction.SEAT_GRANTED).reason,
            "Captain pick",
        )

    def test_grant_needs_a_reason(self) -> None:
        response = self.client.post(
            self.url(self.captain, "grant"),
            {"signup_id": self.waiting[0].pk},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(EventRosterSeat.objects.get(pk=self.captain.pk).signup_id)

    def test_grant_refusal_is_400(self) -> None:
        self.client.post(
            self.url(self.captain, "grant"),
            {"signup_id": self.waiting[0].pk, "reason": "r"},
            format="json",
        )
        response = self.client.post(
            self.url(self.captain, "grant"),
            {"signup_id": self.waiting[1].pk, "reason": "r"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("taken", response.json()["error"])

    def test_grant_maybe_into_non_maybe_seat_409_under_confirm(self) -> None:
        set_org_override_policy(
            self.org, StaffOverridePolicy.CONFIRM, ["maybe_special_seat"]
        )
        maybe = create_tentative_signup(self.event, self.make_user(), actor=SYSTEM)
        response = self.client.post(
            self.url(self.captain, "grant"),
            {"signup_id": maybe.pk, "reason": "r"},
            format="json",
        )
        self.assertEqual(response.status_code, 409, response.content)
        body = response.json()
        self.assertFalse(body["blocked"])
        self.assertEqual(
            [v["code"] for v in body["violations"]], ["maybe_special_seat"]
        )
        self.assertIsNone(EventRosterSeat.objects.get(pk=self.captain.pk).signup_id)

    def test_grant_maybe_into_non_maybe_seat_200_under_silent(self) -> None:
        maybe = create_tentative_signup(self.event, self.make_user(), actor=SYSTEM)
        response = self.client.post(
            self.url(self.captain, "grant"),
            {"signup_id": maybe.pk, "reason": "r"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["seat"]["signup"], maybe.pk)

    def test_grant_api_ack_codes_confirm_then_200(self) -> None:
        set_org_override_policy(
            self.org, StaffOverridePolicy.CONFIRM, ["maybe_special_seat"]
        )
        maybe = create_tentative_signup(self.event, self.make_user(), actor=SYSTEM)
        response = self.client.post(
            self.url(self.captain, "grant"),
            {
                "signup_id": maybe.pk,
                "reason": "Captain pick",
                "acknowledged_codes": ["maybe_special_seat"],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        body: dict[str, Any] = response.json()
        self.assertEqual(body["seat"]["signup"], maybe.pk)
        self.assertEqual(body["signup"]["status"], SignupStatus.APPROVED)
        entry = SignupLedgerEntry.objects.get(
            signup=maybe, action=SignupAction.SEAT_GRANTED
        )
        self.assertEqual(entry.rules_overridden, ["maybe_special_seat"])

    def test_grant_api_non_staff_403_before_discord_lookup(self) -> None:
        self.as_outsider()
        with patch("events.rosters.staff.get_member_role_ids") as lookup:
            response = self.client.post(
                self.url(self.captain, "grant"),
                {"signup_id": self.waiting[0].pk, "reason": "r"},
                format="json",
            )
        self.assertEqual(response.status_code, 403)
        lookup.assert_not_called()

    def test_grant_signup_of_another_event_is_404(self) -> None:
        other = self.gated_event(roster("main", 2))
        stranger = self.rsvp(other, self.make_user())
        response = self.client.post(
            self.url(self.captain, "grant"),
            {"signup_id": stranger.pk, "reason": "r"},
            format="json",
        )
        self.assertEqual(response.status_code, 404)

    def test_release(self) -> None:
        self.client.post(
            self.url(self.captain, "grant"),
            {"signup_id": self.waiting[0].pk, "reason": "r"},
            format="json",
        )
        response = self.client.post(
            self.url(self.captain, "release"),
            {"reason": "changed", "to": "fill"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(response.json()["seat"]["signup"])
        self.assertEqual(
            EventSignup.objects.get(pk=self.waiting[0].pk).status,
            SignupStatus.WAITLISTED,
        )

    def test_release_rejects_an_unknown_destination(self) -> None:
        response = self.client.post(
            self.url(self.captain, "release"),
            {"reason": "x", "to": "elsewhere"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_hold_and_cancel(self) -> None:
        event = self.gated_event(roster("main", 3))
        response = self.client.post(
            self.hold_url(event),
            {"discord_id": "1" * 18, "note": "Last season's coach"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(body["kind"], SeatKind.HELD)
        self.assertEqual(body["held_for_note"], "Last season's coach")
        seat = EventRosterSeat.objects.get(pk=body["id"])

        detail = self.client.get(f"/api/events/{event.pk}/").json()
        public = detail["rosters"][0]["seats"][0]
        self.assertEqual(
            (public["held_for_note"], public["held_for_discord_id"]), ("", "")
        )
        staff_view = self.client.get(f"/api/events/{event.pk}/rosters/").json()
        self.assertEqual(
            staff_view["rosters"][0]["held"][0]["held_for_note"], "Last season's coach"
        )

        self.assertEqual(self.client.delete(self.url(seat)).status_code, 204)
        self.assertFalse(EventRosterSeat.objects.filter(pk=seat.pk).exists())

    def test_hold_validation(self) -> None:
        event = self.gated_event(roster("main", 3))
        for body in ({"note": ""}, {"note": "x", "discord_id": "abc"}, {}):
            self.assertEqual(
                self.client.post(self.hold_url(event), body, format="json").status_code,
                400,
                body,
            )
        self.assertEqual(
            self.client.post(
                self.hold_url(event, "nope"), {"note": "x"}, format="json"
            ).status_code,
            404,
        )

    def test_hold_on_a_full_roster_is_400(self) -> None:
        response = self.client.post(
            self.hold_url(self.event), {"note": "x"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_delete_of_a_template_seat_is_400(self) -> None:
        self.assertEqual(self.client.delete(self.url(self.captain)).status_code, 400)

    def test_non_staff_get_403(self) -> None:
        event = self.gated_event(roster("main", 3))
        self.as_outsider()
        calls = [
            self.client.post(
                self.url(self.captain, "grant"),
                {"signup_id": self.waiting[0].pk, "reason": "r"},
                format="json",
            ),
            self.client.post(
                self.url(self.captain, "release"), {"reason": "r"}, format="json"
            ),
            self.client.delete(self.url(self.captain)),
            self.client.post(self.hold_url(event), {"note": "x"}, format="json"),
        ]
        self.assertEqual([c.status_code for c in calls], [403] * 4)
        self.assertEqual(event_rosters(event)[0].seats.count(), 0)

    def test_anonymous_get_401_or_403(self) -> None:
        self.client.force_authenticate(user=None)
        response = self.client.post(
            self.url(self.captain, "grant"),
            {"signup_id": self.waiting[0].pk, "reason": "r"},
            format="json",
        )
        self.assertIn(response.status_code, (401, 403))
