import json
from typing import Any
from unittest.mock import patch

from django.core.serializers.json import DjangoJSONEncoder
from rest_framework.test import APIClient

from app.models import CustomUser, GameType
from discordbot.models import DiscordMessageLog
from events.constants import ActorRole, Commitment, SignupMeans, SignupStatus
from events.discord.handlers import (
    handle_rank_medal_select,
    handle_signup_button,
    handle_tentative_button,
)
from events.discord.reactions import handle_reaction_signup
from events.models import Event, EventSignup, SignupLedgerEntry
from events.signups.admission import SignupRefused, decide_signup
from events.signups.ledger import SignupActor
from events.signups.lifecycle import create_tentative_signup, process_rsvp
from events.tests.base import EventTestCase
from org.conduct.eligibility import Tier
from org.models import OrgUser
from org.models_profiles import PlayerDotaProfile

ATTEMPT = "0b6f0b52-2a43-4b8e-9d71-8a1f2a9f9c11"
_ids = iter(range(1, 1000))


def _web(user: CustomUser) -> SignupActor:
    return SignupActor(user=user, role=ActorRole.MEMBER, means=SignupMeans.WEB)


def _wire(value: object) -> Any:
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder))


class SignupAdmissionParityTests(EventTestCase):
    """Every public transport returns the same reasons for the same attempt."""

    def setUp(self) -> None:
        super().setUp()
        self.api = APIClient()
        self.notify = self.enterContext(
            patch("events.discord.notify_signup_changed", autospec=True)
        )

    def _player(self) -> CustomUser:
        n = next(_ids)
        user = CustomUser.objects.create_user(username=f"parity_{n}", password="pw")
        user.discordId = str(300_000_000_000_000_000 + n)
        user.save()
        org_user = OrgUser.objects.create(user=user, organization=self.org)
        profile = PlayerDotaProfile.objects.create(org_user=org_user, pos_1=True)
        profile.declare_rank("active")
        profile.rank_medal = "Legend 3"
        profile.save()
        return user

    def _event(self, handling: str) -> Event:
        event = self.make_event(
            game_type=GameType.DOTA2,
            ineligible_signup_handling=handling,
            require_steam_id=True,
            require_mmr_verified=True,
            refusal_fix_channel_id="123456789012345678",
        )
        message = str(900_000_000 + event.pk)
        DiscordMessageLog.objects.create(
            channel_id="1",
            embed_data={},
            source="event_announcement",
            source_id=event.pk,
            discord_message_id=message,
            success=True,
        )
        return event

    def _message(self, event: Event) -> str:
        return str(900_000_000 + event.pk)

    def _expected(self, event: Event, user: CustomUser, intent: Commitment) -> Any:
        decision = decide_signup(event, user, intent=intent, existing=None)
        return _wire(decision.result.as_dicts())

    def _refusals(self, event: Event, user: CustomUser) -> dict[str, Any]:
        self.api.force_authenticate(user)
        http = self.api.post(
            f"/api/events/{event.pk}/signup/", {"intent": "rsvp"}, format="json"
        )
        self.assertEqual(http.status_code, 400, http.content)
        with self.assertRaises(SignupRefused) as direct:
            process_rsvp(event, user, actor=_web(user))
        with self.assertRaises(SignupRefused) as maybe:
            create_tentative_signup(event, user, actor=_web(user))
        out = {
            "http": http.json()["reasons"],
            "direct": _wire(direct.exception.result.as_dicts()),
            "button": handle_signup_button(event.pk, user.discordId, user.username),
            "medal": handle_rank_medal_select(event.pk, user.discordId, "Legend 3"),
            "reaction": handle_reaction_signup(
                self._message(event), user.discordId, attempt_id=ATTEMPT
            ).model_dump(mode="json"),
            "maybe_direct": _wire(maybe.exception.result.as_dicts()),
            "maybe_button": handle_tentative_button(event.pk, user.discordId),
        }
        return out

    def test_mixed_refusal_is_identical_on_every_transport(self) -> None:
        event = self._event("refuse")
        user = self._player()
        before = SignupLedgerEntry.objects.count()
        with (
            patch(
                "events.eligibility.checks.conduct.conduct_tier",
                return_value=Tier.BLOCK,
            ),
            self.captureOnCommitCallbacks(execute=True),
        ):
            main = self._expected(event, user, Commitment.MAIN)
            maybe = self._expected(event, user, Commitment.MAYBE)
            out = self._refusals(event, user)

        codes = [r["code"] for r in main]
        self.assertEqual(
            sorted(codes),
            sorted(["steam_id_missing", "mmr_unverified", "conduct_below_threshold"]),
        )
        self.assertIn("block", {r["severity"] for r in main})
        self.assertIn("needs_approval", {r["severity"] for r in main})
        self.assertTrue(all(r["fixes"] and r["fix"] == r["fixes"][0] for r in main))
        for name in ("http", "direct"):
            with self.subTest(transport=name):
                self.assertEqual(out[name], main)
        for name in ("button", "medal", "reaction"):
            with self.subTest(transport=name):
                self.assertEqual(out[name]["action"], "refused", out[name])
                self.assertEqual(out[name]["reasons"], main)
                self.assertEqual(out[name]["event_id"], event.pk)
        self.assertEqual(out["maybe_direct"], maybe)
        self.assertEqual(out["maybe_button"]["action"], "refused")
        self.assertEqual(out["maybe_button"]["reasons"], maybe)

        self.assertFalse(EventSignup.objects.filter(event=event, user=user).exists())
        self.assertEqual(SignupLedgerEntry.objects.count(), before)
        self.notify.assert_not_called()

    def test_stale_preview_is_superseded_by_submit_decision(self) -> None:
        event = self._event("pending_approval")
        user = self._player()
        self.api.force_authenticate(user)
        preview = self.api.get(f"/api/events/{event.pk}/eligibility/?intent=main")
        self.assertTrue(preview.json()["admissible"])

        Event.objects.filter(pk=event.pk).update(ineligible_signup_handling="refuse")
        fresh = Event.objects.get(pk=event.pk)
        expected = self._expected(fresh, user, Commitment.MAIN)
        resp = self.api.post(
            f"/api/events/{event.pk}/signup/", {"intent": "rsvp"}, format="json"
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertEqual(resp.json()["reasons"], expected)
        self.assertEqual(
            handle_signup_button(event.pk, user.discordId)["reasons"], expected
        )

    def test_same_request_profile_write_rolls_back_on_refusal(self) -> None:
        event = self._event("refuse")
        user = self._player()
        self.api.force_authenticate(user)
        resp = self.api.post(
            f"/api/events/{event.pk}/signup/",
            {"intent": "rsvp", "profile": {"steam_account_id": "98765"}},
            format="json",
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertEqual(
            [r["code"] for r in resp.json()["reasons"]], ["mmr_unverified"]
        )
        user.refresh_from_db()
        self.assertIsNone(user.steam_account_id)

    def test_pending_success_reasons_match_across_transports(self) -> None:
        event = self._event("pending_approval")
        web, button, reaction = self._player(), self._player(), self._player()
        expected = self._expected(event, web, Commitment.MAIN)
        self.assertEqual(
            [r["code"] for r in expected], ["steam_id_missing", "mmr_unverified"]
        )

        self.api.force_authenticate(web)
        resp = self.api.post(
            f"/api/events/{event.pk}/signup/", {"intent": "rsvp"}, format="json"
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()["status"], SignupStatus.PENDING_APPROVAL)
        self.assertEqual(resp.json()["eligibility_reasons"], expected)

        clicked = handle_signup_button(event.pk, button.discordId, button.username)
        self.assertEqual(clicked["action"], "signed_up")
        self.assertEqual(clicked["status"], SignupStatus.PENDING_APPROVAL)
        self.assertEqual(clicked["reasons"], expected)

        reacted = handle_reaction_signup(
            self._message(event), reaction.discordId, attempt_id=ATTEMPT
        ).model_dump(mode="json")
        self.assertEqual(reacted["detail"], SignupStatus.PENDING_APPROVAL)
        self.assertEqual(reacted["reasons"], expected)
