"""Tests for Discord reaction → EventSignup flow."""

from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from discordbot.models import DiscordMessageLog
from discordbot.schemas import ReactionResponse
from events.constants import EventState, SignupAction, SignupMeans, SignupStatus
from events.discord import handle_reaction_cancel, handle_reaction_signup
from events.models import Event, EventSignup, SignupLedgerEntry
from events.tests.base import EventTestCase
from events.tests.test_signup_endpoint import ENSURE, LOCMEM, NOTICE, fake_ensure
from org.models import Organization
from steam.services import account_lookup
from user.models import PositionsModel

INTERNAL_TOKEN = "reaction-test-token"

ATTEMPT = "0b6f0b52-2a43-4b8e-9d71-8a1f2a9f9c11"


class HandleReactionSignupTest(EventTestCase):
    """Test handle_reaction_signup() — the direct handler (no Discord API)."""

    def setUp(self):
        super().setUp()
        self.event.state = EventState.SIGNUPS_OPEN
        self.event.auto_approve = True
        self.event.save()

        # Simulate an announcement message log entry
        self.log_entry = DiscordMessageLog.objects.create(
            channel_id="1482767177063858216",
            embed_data={"title": "Test"},
            source="event_announcement",
            source_id=self.event.pk,
            discord_message_id="999888777",
            success=True,
        )
        # Give the test user a discord ID
        self.user.discordId = "100000000000000001"
        self.user.save()

    def test_creates_signup_on_checkmark_reaction(self):
        result = handle_reaction_signup(
            "999888777", "100000000000000001", attempt_id=ATTEMPT
        )
        self.assertTrue(result.success)
        self.assertTrue(
            EventSignup.objects.filter(event=self.event, user=self.user).exists()
        )

    def test_returns_signup_status(self):
        result = handle_reaction_signup(
            "999888777", "100000000000000001", attempt_id=ATTEMPT
        )
        self.assertTrue(result.success)
        # Returns the resulting signup status (varies based on requirements)
        valid_statuses = [s.value for s in SignupStatus]
        self.assertIn(result.detail, valid_statuses)

    def test_skips_unknown_message(self):
        result = handle_reaction_signup(
            "000000000", "100000000000000001", attempt_id=ATTEMPT
        )
        self.assertFalse(result.success)
        self.assertEqual(result.detail, "not_event_message")

    def test_skips_unlinked_discord_user(self):
        result = handle_reaction_signup(
            "999888777", "999999999999999999", attempt_id=ATTEMPT
        )
        self.assertFalse(result.success)
        self.assertEqual(result.detail, "user_not_linked")

    def test_skips_duplicate_signup(self):
        handle_reaction_signup("999888777", "100000000000000001", attempt_id=ATTEMPT)
        result = handle_reaction_signup(
            "999888777", "100000000000000001", attempt_id=ATTEMPT
        )
        self.assertFalse(result.success)
        self.assertEqual(result.detail, "signup_refused")
        self.assertIn("already_signed_up", [r.code for r in result.reasons])

    def test_skips_closed_event(self):
        self.event.state = EventState.COMPLETED
        self.event.save()
        result = handle_reaction_signup(
            "999888777", "100000000000000001", attempt_id=ATTEMPT
        )
        self.assertFalse(result.success)
        self.assertEqual(result.detail, "signup_refused")
        self.assertEqual(result.reasons[0].code, "event_not_accepting_signups")


class HandleReactionCancelTest(EventTestCase):
    """Test handle_reaction_cancel() — cancel signup via reaction."""

    def setUp(self):
        super().setUp()
        self.event.state = EventState.SIGNUPS_OPEN
        self.event.auto_approve = True
        self.event.save()

        self.log_entry = DiscordMessageLog.objects.create(
            channel_id="1482767177063858216",
            embed_data={"title": "Test"},
            source="event_announcement",
            source_id=self.event.pk,
            discord_message_id="999888777",
            success=True,
        )
        self.user.discordId = "100000000000000001"
        self.user.save()

    def test_cancels_existing_signup(self):
        # First sign up
        handle_reaction_signup("999888777", "100000000000000001", attempt_id=ATTEMPT)
        self.assertTrue(
            EventSignup.objects.filter(event=self.event, user=self.user).exists()
        )

        # Then cancel
        success, detail = handle_reaction_cancel("999888777", "100000000000000001")
        self.assertTrue(success)
        self.assertEqual(detail, "cancelled")

        signup = EventSignup.objects.get(event=self.event, user=self.user)
        self.assertEqual(signup.status, SignupStatus.CANCELLED)

        entries = SignupLedgerEntry.objects.filter(event=self.event).exclude(
            action=SignupAction.BACKFILLED
        )
        self.assertEqual(entries.count(), 2)
        for entry in entries:
            self.assertEqual(entry.means, SignupMeans.DISCORD_REACTION)
            self.assertEqual(
                entry.correlation_id, "reaction:999888777:100000000000000001"
            )

    def test_skips_when_no_signup_exists(self):
        success, detail = handle_reaction_cancel("999888777", "100000000000000001")
        self.assertFalse(success)
        self.assertEqual(detail, "no_signup")

    def test_skips_unknown_message(self):
        success, detail = handle_reaction_cancel("000000000", "100000000000000001")
        self.assertFalse(success)
        self.assertEqual(detail, "not_event_message")


@override_settings(
    STEAM_ACCOUNT_LOOKUP_ENABLED=True,
    CACHES=LOCMEM,
    INTERNAL_SERVICE_TOKEN=INTERNAL_TOKEN,
)
class ReactionSignupFriendIdTest(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        self.event_fid = self.make_event(require_steam_id=True)
        DiscordMessageLog.objects.create(
            channel_id="1482767177063858216",
            embed_data={"title": "Test"},
            source="event_announcement",
            source_id=self.event_fid.pk,
            discord_message_id="555444333",
            success=True,
        )
        self.member = self.make_user()
        self.member.discordId = "100000000000000555"
        self.member.steam_account_id = 880001
        self.member.save()
        self.client_api = APIClient()

    def react(self) -> ReactionResponse:
        return handle_reaction_signup(
            "555444333", self.member.discordId, attempt_id=ATTEMPT
        )

    def view(self) -> dict:
        self.client_api.credentials(HTTP_X_INTERNAL_TOKEN=INTERNAL_TOKEN)
        resp = self.client_api.post(
            reverse("internal_discord_reaction_signup"),
            {
                "discord_message_id": "555444333",
                "discord_user_id": self.member.discordId,
                "attempt_id": "3f0c5f1e-1c1a-4c51-9f8e-1b2a3c4d5e6f",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()

    def test_not_found_refuses(self) -> None:
        with patch(ENSURE, side_effect=fake_ensure(False)):
            result = self.react()
        self.assertFalse(result.success)
        self.assertEqual(result.action, "refused")
        self.assertEqual(
            [r.code for r in result.reasons or []], ["steam_account_not_found"]
        )
        self.assertFalse(
            EventSignup.objects.filter(event=self.event_fid, user=self.member).exists()
        )
        self.assertIsNotNone(
            CustomUser.objects.nocache()
            .get(pk=self.member.pk)
            .steam_account_not_found_at
        )

    def test_not_found_view_carries_reentry_payload(self) -> None:
        with patch(ENSURE, side_effect=fake_ensure(False)):
            body = self.view()
        self.assertFalse(body["success"])
        self.assertEqual(body["action"], "refused")
        self.assertEqual(body["reasons"][0]["code"], "steam_account_not_found")
        self.assertIn("Friend ID 880001", body["message"])
        self.assertEqual(body["prefill"], {"friend_id": ""})
        self.assertEqual(body["game_type"], self.event_fid.game_type)
        self.assertEqual(body["event_id"], self.event_fid.pk)
        self.assertTrue(body["modal_config"]["require_steam_id"])

    def test_unreachable_admits_with_notice(self) -> None:
        with patch(ENSURE, side_effect=fake_ensure(None)):
            body = self.view()
        self.assertTrue(body["success"])
        self.assertEqual(body["notice"], NOTICE.format(id=880001))
        self.assertEqual(body["event_id"], self.event_fid.pk)
        self.assertTrue(
            CustomUser.objects.nocache()
            .get(pk=self.member.pk)
            .steam_account_unconfirmed
        )

    def test_exists_has_no_notice(self) -> None:
        with patch(ENSURE, side_effect=fake_ensure(True)):
            body = self.view()
        self.assertTrue(body["success"])
        self.assertIsNone(body["notice"])


@override_settings(
    STEAM_ACCOUNT_LOOKUP_ENABLED=True,
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class ReactionSignupTransportTest(TransactionTestCase):
    def setUp(self) -> None:
        cache.clear()
        owner = CustomUser.objects.create(username="rst-owner")
        org = Organization.objects.create(name="RST Org", owner=owner)
        self.event = Event.objects.create(
            organization=org,
            name="RST Event",
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            created_by=owner,
            auto_approve=True,
            require_steam_id=True,
        )
        DiscordMessageLog.objects.create(
            channel_id="1482767177063858216",
            embed_data={"title": "Test"},
            source="event_announcement",
            source_id=self.event.pk,
            discord_message_id="555444999",
            success=True,
        )
        self.user = CustomUser.objects.create(
            username="rst-user",
            discordId="100000000000000999",
            steam_account_id=880002,
            positions=PositionsModel.objects.create(),
        )
        log_patcher = patch.object(account_lookup, "log")
        self.lookup_log = log_patcher.start()
        self.addCleanup(log_patcher.stop)
        fetch_patcher = patch.object(account_lookup, "_fetch", return_value=None)
        self.fetch = fetch_patcher.start()
        self.addCleanup(fetch_patcher.stop)

    def test_unreachable_one_fetch_outside_atomic(self) -> None:
        result = handle_reaction_signup(
            "555444999", self.user.discordId, attempt_id=ATTEMPT
        )
        self.assertTrue(result.success)
        self.fetch.assert_called_once()
        logged = [
            c.args[0]
            for level in ("error", "warning", "info", "debug")
            for c in getattr(self.lookup_log, level).call_args_list
        ]
        self.assertNotIn("steam_account_lookup_in_atomic", logged)
