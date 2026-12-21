from typing import Any
from unittest.mock import MagicMock, patch

from django.conf import settings
from structlog.testing import capture_logs

from app.models import CustomUser, GameType
from discordbot.internal_client.signup_actions import _validated
from discordbot.schemas import ReactionResponse
from events.constants import Commitment, EventState, SignupStatus
from events.discord.handlers import (
    handle_battle_cup_submit,
    handle_rank_medal_select,
    handle_screenshot_upload,
    handle_signup_button,
    handle_signup_modal_submit,
    handle_tentative_button,
)
from events.models import Event, EventSignup
from events.schemas import SignupActionResponse
from events.signups.admission import decide_signup
from events.tests.base import EventTestCase
from org.models import OrgUser
from org.models_profiles import PlayerDeadlockProfile, PlayerDotaProfile

DISCORD_ID = "300000000000000042"
SCREENSHOT = "https://cdn.discordapp.com/attachments/1/2/rank.png"


class SignupRefusalStageTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.player = CustomUser.objects.create_user(
            username="stage_player", password="pw"
        )
        self.player.discordId = DISCORD_ID
        self.player.save()
        self.org_user = OrgUser.objects.create(user=self.player, organization=self.org)

    def _refusing(self, **overrides: object) -> Event:
        fields: dict[str, object] = {
            "require_steam_id": True,
            "ineligible_signup_handling": "refuse",
            "game_type": GameType.DOTA2,
        }
        fields.update(overrides)
        return self.make_event(**fields)

    def _complete_dota(self, **fields: object) -> PlayerDotaProfile:
        profile = PlayerDotaProfile.objects.create(org_user=self.org_user, pos_1=True)
        profile.declare_rank(str(fields.pop("rank_status", "active")))
        profile.rank_medal = str(fields.pop("rank_medal", "Legend"))
        for name, value in fields.items():
            setattr(profile, name, value)
        profile.save()
        return profile

    def _expected(self, event: Event, intent: Commitment) -> list[dict[str, Any]]:
        existing = EventSignup.objects.filter(event=event, user=self.player).first()
        return decide_signup(
            event, self.player, intent=intent, existing=existing
        ).result.as_dicts()

    def _assert_refused(
        self, result: dict[str, Any], event: Event, expected: list[dict[str, Any]]
    ) -> None:
        self.assertEqual(result["action"], "refused", result)
        self.assertEqual(result["reasons"], expected)
        self.assertTrue(result["message"])
        self.assertEqual(result["event_id"], event.pk)
        self.assertEqual(
            result["event"],
            {
                "event_id": event.pk,
                "title": event.name,
                "url": f"{settings.SITE_URL.rstrip('/')}/events/{event.pk}",
                "reachability_check": False,
                "confirmation_note": None,
            },
        )
        SignupActionResponse.model_validate(result)
        self.assertFalse(
            EventSignup.objects.filter(event=event, user=self.player).exists()
        )

    def test_button_direct_refusal_carries_complete_reasons(self) -> None:
        event = self._refusing()
        self._complete_dota()
        expected = self._expected(event, Commitment.MAIN)
        self.assertEqual([r["code"] for r in expected], ["steam_id_missing"])

        with capture_logs() as logs:
            result = handle_signup_button(event.pk, DISCORD_ID, "stage_player")

        self._assert_refused(result, event, expected)
        refused = [log for log in logs if log["event"] == "signup_refused"]
        self.assertEqual(len(refused), 1)
        self.assertEqual(refused[0]["means"], "discord_button")

    def test_button_with_fixable_profile_still_opens_modal(self) -> None:
        event = self._refusing()
        result = handle_signup_button(event.pk, DISCORD_ID, "stage_player")
        self.assertEqual(result["action"], "needs_modal")

    def test_button_duplicate_is_a_structured_refusal(self) -> None:
        event = self.make_event(game_type=GameType.DOTA2)
        self._complete_dota()
        EventSignup.objects.create(
            event=event, user=self.player, status=SignupStatus.APPROVED
        )
        result = handle_signup_button(event.pk, DISCORD_ID, "stage_player")
        self.assertEqual(result["action"], "refused")
        self.assertEqual([r["code"] for r in result["reasons"]], ["already_signed_up"])

    def test_early_closed_event_for_unlinked_user_creates_no_account(self) -> None:
        event = self.make_event(state=EventState.CANCELLED)
        users = CustomUser.objects.count()
        with capture_logs() as logs:
            result = handle_signup_button(event.pk, "300000000000000099", "nobody_yet")
        self.assertEqual(result["action"], "refused")
        self.assertEqual(
            [r["code"] for r in result["reasons"]], ["event_not_accepting_signups"]
        )
        self.assertEqual(CustomUser.objects.count(), users)
        refused = [log for log in logs if log["event"] == "signup_refused"]
        self.assertEqual(len(refused), 1)
        self.assertEqual(refused[0]["system"], "events")
        self.assertEqual(refused[0]["subsystem"], "eligibility")

    def test_tentative_disabled_event_is_structured(self) -> None:
        event = self.make_event(allow_user_signups=False)
        result = handle_tentative_button(event.pk, DISCORD_ID, "stage_player")
        self.assertEqual(result["action"], "refused")
        self.assertEqual(
            [r["code"] for r in result["reasons"]], ["user_signups_disabled"]
        )

    def test_repeated_maybe_keeps_already_tentative_action(self) -> None:
        event = self.make_event()
        self.assertEqual(
            handle_tentative_button(event.pk, DISCORD_ID, "stage_player")["action"],
            "tentative",
        )
        result = handle_tentative_button(event.pk, DISCORD_ID, "stage_player")
        self.assertEqual(result["action"], "already_tentative")
        self.assertEqual([r["code"] for r in result["reasons"]], ["already_signed_up"])
        SignupActionResponse.model_validate(result)

    def test_deadlock_final_submit_refusal_rolls_back_profile(self) -> None:
        event = self._refusing(game_type=GameType.DEADLOCK)
        expected = self._expected(event, Commitment.MAIN)
        result = handle_signup_modal_submit(
            event.pk,
            DISCORD_ID,
            values={"friend_id": "", "deadlock_rank": "Ritualist"},
            game_type=GameType.DEADLOCK,
        )
        self._assert_refused(result, event, expected)
        self.assertFalse(
            PlayerDeadlockProfile.objects.filter(org_user=self.org_user).exists()
        )

    def test_rank_medal_refusal_rolls_back_medal(self) -> None:
        event = self._refusing()
        self._complete_dota(rank_medal="Herald")
        expected = self._expected(event, Commitment.MAIN)
        result = handle_rank_medal_select(event.pk, DISCORD_ID, "Legend 3")
        self._assert_refused(result, event, expected)
        profile = PlayerDotaProfile.objects.get(org_user=self.org_user)
        self.assertEqual(profile.rank_medal, "Herald")

    def test_battle_cup_refusal_is_structured(self) -> None:
        event = self._refusing()
        self._complete_dota(rank_status="never", battle_cup_tier=2)
        expected = self._expected(event, Commitment.MAIN)
        result = handle_battle_cup_submit(event.pk, DISCORD_ID, "4")
        self._assert_refused(result, event, expected)
        profile = PlayerDotaProfile.objects.get(org_user=self.org_user)
        self.assertEqual(profile.battle_cup_tier, 2)

    def test_screenshot_completion_refusal_is_structured(self) -> None:
        event = self._refusing(discord_require_rank_screenshot=True)
        profile = self._complete_dota(rank_screenshot=SCREENSHOT)
        expected = self._expected(event, Commitment.MAIN)
        profile.rank_screenshot = ""
        profile.save()
        result = handle_screenshot_upload(event.pk, DISCORD_ID, "rank", SCREENSHOT)
        self.assertFalse(result["success"])
        self.assertFalse(result["signed_up"])
        self._assert_refused(result, event, expected)
        profile = PlayerDotaProfile.objects.get(org_user=self.org_user)
        self.assertFalse(profile.rank_screenshot)

    def test_stale_follow_up_sees_new_refuse_policy(self) -> None:
        event = self.make_event(require_steam_id=True, game_type=GameType.DOTA2)
        self._complete_dota()
        Event.objects.filter(pk=event.pk).update(ineligible_signup_handling="refuse")
        expected = self._expected(Event.objects.get(pk=event.pk), Commitment.MAIN)
        result = handle_rank_medal_select(event.pk, DISCORD_ID, "Legend 3")
        self._assert_refused(result, event, expected)

    def test_stale_follow_up_after_close_is_structured(self) -> None:
        event = self.make_event(game_type=GameType.DOTA2)
        self._complete_dota()
        Event.objects.filter(pk=event.pk).update(state=EventState.CANCELLED)
        result = handle_rank_medal_select(event.pk, DISCORD_ID, "Legend 3")
        self.assertEqual(result["action"], "refused")
        self.assertEqual(
            [r["code"] for r in result["reasons"]], ["event_not_accepting_signups"]
        )

    def test_pending_success_carries_reasons_and_legacy_labels(self) -> None:
        event = self.make_event(require_steam_id=True, game_type=GameType.DOTA2)
        self._complete_dota()
        result = handle_signup_button(event.pk, DISCORD_ID, "stage_player")
        self.assertEqual(result["action"], "signed_up")
        self.assertEqual(result["status"], SignupStatus.PENDING_APPROVAL)
        self.assertTrue(result["unmet_labels"])
        self.assertEqual([r["code"] for r in result["reasons"]], ["steam_id_missing"])
        self.assertEqual(result["event_id"], event.pk)
        SignupActionResponse.model_validate(result)

    def test_client_round_trip_keeps_reasons(self) -> None:
        event = self._refusing()
        self._complete_dota()
        result = handle_signup_button(event.pk, DISCORD_ID, "stage_player")
        resp = MagicMock(ok=True)
        resp.json.return_value = result
        validated = _validated(resp, default={})
        self.assertEqual(validated["action"], "refused")
        self.assertEqual(validated["reasons"], result["reasons"])
        self.assertEqual(validated["event"], result["event"])

    def test_validation_errors_stay_errors(self) -> None:
        event = self.make_event(game_type=GameType.DOTA2)
        self._complete_dota()
        result = handle_battle_cup_submit(event.pk, DISCORD_ID, "nine")
        self.assertEqual(result["action"], "error")

    def test_reaction_response_keeps_refusal_context(self) -> None:
        payload = {
            "success": False,
            "detail": "signup_refused",
            "action": "refused",
            "event_id": 5,
            "event": {"event_id": 5, "title": "E", "url": "https://x/events/5"},
            "reasons": [
                {
                    "code": "steam_id_missing",
                    "severity": "needs_approval",
                    "rule": "r",
                    "message": "m",
                }
            ],
        }
        parsed = ReactionResponse.model_validate(payload)
        self.assertEqual(parsed.action, "refused")
        self.assertEqual(parsed.event_id, 5)
        self.assertEqual(parsed.reasons[0].code, "steam_id_missing")
        self.assertIsNotNone(parsed.event)

    def test_unexpected_errors_are_not_refusals(self) -> None:
        event = self.make_event(game_type=GameType.DOTA2)
        self._complete_dota()
        with patch(
            "events.signups.lifecycle.admit_signup", side_effect=ValueError("boom")
        ):
            result = handle_signup_button(event.pk, DISCORD_ID, "stage_player")
        self.assertEqual(result, {"action": "error", "message": "boom"})
