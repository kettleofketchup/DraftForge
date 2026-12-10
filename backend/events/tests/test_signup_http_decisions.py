from unittest.mock import patch

from rest_framework.test import APIClient

from app.models import CustomUser
from events.constants import EventState, SignupStatus
from events.models import Event, EventSignup
from events.signups import admission
from events.signups.serializers import EventSignupSerializer
from events.tests.base import EventTestCase
from org.models import OrgUser

CHANNEL = "123456789012345678"
GUILD = "876543210987654321"
LEGACY_REASON = {
    "code": "steam_id_missing",
    "severity": "needs_approval",
    "rule": "steam-id",
    "message": "This event requires a Steam ID.",
    "fix": {"kind": "update_profile", "url": "https://old.example/profile"},
    "params": {"checked": "kept"},
}


class SignupHttpDecisionTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.api = APIClient()

    def _user(self, name: str) -> CustomUser:
        return CustomUser.objects.create_user(username=name, password="pw")

    def _eligibility(self, event: Event, intent: str = "main") -> dict[str, object]:
        resp = self.api.get(f"/api/events/{event.pk}/eligibility/?intent={intent}")
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()

    def _post(self, event: Event, intent: str = "rsvp", **extra: object) -> object:
        return self.api.post(
            f"/api/events/{event.pk}/signup/",
            {"intent": intent, **extra},
            format="json",
        )

    def test_get_reports_policy_decision_without_writes(self) -> None:
        pending = self.make_event(require_steam_id=True)
        refusing = self.make_event(
            require_steam_id=True, ineligible_signup_handling="refuse"
        )
        user = self._user("http_decision_get")
        self.api.force_authenticate(user)

        pending_body = self._eligibility(pending)
        refusing_body = self._eligibility(refusing)

        self.assertTrue(pending_body["admissible"])
        self.assertFalse(refusing_body["admissible"])
        self.assertEqual(
            [r["code"] for r in refusing_body["reasons"]], ["steam_id_missing"]
        )
        self.assertEqual(refusing_body["reasons"][0]["fixes"][0]["kind"], "link_steam")
        self.assertFalse(OrgUser.objects.filter(user=user).exists())
        self.assertFalse(EventSignup.objects.filter(user=user).exists())

    def test_get_includes_duplicate_and_state_reasons(self) -> None:
        event = self.make_event()
        user = self._user("http_decision_dup")
        self.api.force_authenticate(user)
        self.assertEqual(self._post(event).status_code, 201)

        body = self._eligibility(event)
        self.assertFalse(body["admissible"])
        self.assertEqual([r["code"] for r in body["reasons"]], ["already_signed_up"])
        self.assertTrue(self._eligibility(event, "maybe")["admissible"])

        Event.objects.filter(pk=event.pk).update(state=EventState.CANCELLED)
        closed = self._eligibility(event)
        self.assertEqual(
            [r["code"] for r in closed["reasons"]],
            ["event_not_accepting_signups", "already_signed_up"],
        )

    def test_get_matches_post_refusal(self) -> None:
        event = self.make_event(
            require_steam_id=True, ineligible_signup_handling="refuse"
        )
        self.api.force_authenticate(self._user("http_decision_parity"))
        preview = self._eligibility(event)
        resp = self._post(event)
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertEqual(resp.json()["reasons"], preview["reasons"])

    def test_post_refusal_reuses_the_admission_result(self) -> None:
        event = self.make_event(
            require_steam_id=True, ineligible_signup_handling="refuse"
        )
        user = self._user("http_decision_once")
        self.api.force_authenticate(user)
        with patch(
            "events.signups.admission.evaluate_signup",
            wraps=admission.evaluate_signup,
        ) as evaluated:
            resp = self._post(event, profile={"steam_account_id": ""})
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertEqual(evaluated.call_count, 1)
        self.assertEqual(resp.json()["reasons"][0]["code"], "steam_id_missing")
        self.assertFalse(EventSignup.objects.filter(user=user).exists())
        self.assertFalse(OrgUser.objects.filter(user=user).exists())

    def test_refused_profile_write_rolls_back(self) -> None:
        event = self.make_event(min_mmr=3000, ineligible_signup_handling="refuse")
        user = self._user("http_decision_rollback")
        self.api.force_authenticate(user)
        resp = self._post(event, profile={"steam_account_id": "98765"})
        self.assertEqual(resp.status_code, 400, resp.content)
        user.refresh_from_db()
        self.assertIsNone(user.steam_account_id)
        self.assertFalse(OrgUser.objects.filter(user=user).exists())

    def test_input_errors_are_not_admission_refusals(self) -> None:
        event = self.make_event(require_steam_id=True)
        self.api.force_authenticate(self._user("http_decision_input"))
        with patch(
            "events.signups.admission.evaluate_signup",
            wraps=admission.evaluate_signup,
        ) as evaluated:
            bad_intent = self._post(event, intent="bogus")
            bad_profile = self._post(event, profile={"rank_status": "nonsense"})
        self.assertEqual(bad_intent.status_code, 400)
        self.assertEqual(bad_intent.json()["reasons"], [])
        self.assertEqual(bad_profile.status_code, 400)
        self.assertEqual(bad_profile.json()["reasons"], [])
        evaluated.assert_not_called()

    def test_public_request_cannot_claim_staff_placement(self) -> None:
        event = self.make_event(
            require_steam_id=True, ineligible_signup_handling="refuse"
        )
        user = self._user("http_decision_staff_claim")
        self.api.force_authenticate(user)
        resp = self._post(
            event, for_staff_placement=True, actor={"role": "staff"}, reason="x"
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertFalse(EventSignup.objects.filter(user=user).exists())

    def test_host_alone_cannot_use_staff_placement(self) -> None:
        host = self._user("http_decision_host")
        target = self._user("http_decision_target")
        event = self.make_event(host=host)
        self.api.force_authenticate(host)
        resp = self.api.post(
            f"/api/events/{event.pk}/admin-signup/",
            {"user_id": target.pk},
            format="json",
        )
        self.assertEqual(resp.status_code, 403, resp.content)


class HistoricalReasonRoutingTests(EventTestCase):
    def _pending(self) -> tuple[Event, EventSignup]:
        event = self.make_event(require_steam_id=True)
        self.org.discord_server_id = GUILD
        self.org.save(update_fields=["discord_server_id"])
        Event.objects.filter(pk=event.pk).update(refusal_fix_channel_id=CHANNEL)
        event.refresh_from_db()
        member = CustomUser.objects.create_user(username="historical", password="pw")
        signup = EventSignup.objects.create(
            event=event,
            user=member,
            status=SignupStatus.PENDING_APPROVAL,
            eligibility_reasons=[LEGACY_REASON],
        )
        return event, signup

    def _render(self, signup: EventSignup, viewer: CustomUser) -> list[dict]:
        request = type("Req", (), {"user": viewer})()
        return EventSignupSerializer(signup, context={"request": request}).data[
            "eligibility_reasons"
        ]

    def test_staff_sees_current_routes_for_old_json(self) -> None:
        _, signup = self._pending()
        (reason,) = self._render(signup, self.admin)
        kinds = [fix["kind"] for fix in reason["fixes"]]
        self.assertEqual(kinds, ["link_steam", "open_ticket", "contact_host"])
        self.assertEqual(reason["fix"], reason["fixes"][0])
        self.assertEqual(
            reason["fixes"][1]["url"],
            f"https://discord.com/channels/{GUILD}/{CHANNEL}",
        )
        self.assertEqual(reason["message"], LEGACY_REASON["message"])
        self.assertEqual(reason["params"], LEGACY_REASON["params"])

    def test_routing_refresh_does_not_touch_storage(self) -> None:
        _, signup = self._pending()
        before = EventSignup.objects.get(pk=signup.pk)
        self._render(signup, self.admin)
        after = EventSignup.objects.get(pk=signup.pk)
        self.assertEqual(after.eligibility_reasons, [LEGACY_REASON])
        self.assertEqual(after.status, before.status)
        self.assertEqual(after.updated_at, before.updated_at)

    def test_outsider_sees_no_reasons(self) -> None:
        _, signup = self._pending()
        self.assertEqual(self._render(signup, self.unrelated_user), [])
