"""Internal Discord event-state, signup-message and event-DM endpoints."""

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from discordbot.models import (
    DiscordDM,
    DiscordEvent,
    DiscordEventDM,
    DiscordEventMsgSignup,
    DMKind,
    DMType,
)
from events.models import Event
from org.models import Organization, OrgUser

TOKEN = "test-internal-token"
HEADERS = {"HTTP_X_INTERNAL_TOKEN": TOKEN}


@override_settings(INTERNAL_SERVICE_TOKEN=TOKEN)
class EventDMEndpointTest(TestCase):
    def test_create_event_dm_idempotent_on_ledger_entry(self) -> None:
        org = Organization.objects.create(name="Event DM Org")
        user = CustomUser.objects.create_user(username="event_dm_user", password="x")
        org_user = OrgUser.objects.create(user=user, organization=org)
        event = Event.objects.create(
            organization=org,
            scheduled_at="2026-12-01T00:00:00Z",
            name="Event DM Event",
            state="upcoming",
        )
        discord_event = DiscordEvent.objects.create(event=event, guild_id="111")
        ledger = DiscordDM.objects.create(
            kind=DMKind.SIGNUP_REMINDER,
            idempotency_key=f"signup_reminder:event:{event.pk}:user:{user.pk}",
            discord_user_id="1001",
            claimed_at=timezone.now(),
        )
        body = {
            "discord_event": discord_event.pk,
            "org_user": org_user.pk,
            "dm_type": DMType.SIGNUP_REMINDER,
            "delivered": False,
            "ledger_entry": ledger.pk,
        }
        c = APIClient()

        first = c.post(
            "/api/internal/discord/event-dm/", body, format="json", **HEADERS
        )
        second = c.post(
            "/api/internal/discord/event-dm/", body, format="json", **HEADERS
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["id"], second.json()["id"])
        dm = DiscordEventDM.objects.get()
        self.assertEqual(dm.ledger_entry_id, ledger.pk)


@override_settings(INTERNAL_SERVICE_TOKEN=TOKEN)
class DiscordEventEndpointTest(TestCase):
    def _make_discord_event(self) -> DiscordEvent:
        org = Organization.objects.create(name="Internal EP Test Org")
        event = Event.objects.create(
            organization=org,
            scheduled_at="2026-12-01T00:00:00Z",
            name="Internal EP Test Event",
            state="upcoming",
        )
        return DiscordEvent.objects.create(event=event, guild_id="111")

    def test_get_or_create_new(self) -> None:
        org = Organization.objects.create(name="GOC Test Org")
        event = Event.objects.create(
            organization=org,
            scheduled_at="2026-12-01T00:00:00Z",
            name="GOC Test Event",
            state="upcoming",
        )
        c = APIClient()
        resp = c.post(
            "/api/internal/discord/events/get-or-create/",
            {"event_id": event.pk, "guild_id": "555"},
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertIn("id", data)
        self.assertTrue(data["created"])

    def test_get_or_create_existing(self) -> None:
        de = self._make_discord_event()
        c = APIClient()
        resp = c.post(
            "/api/internal/discord/events/get-or-create/",
            {"event_id": de.event_id, "guild_id": "555"},
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["id"], de.pk)
        self.assertFalse(data["created"])

    def test_get_or_create_missing_event_id(self) -> None:
        c = APIClient()
        resp = c.post(
            "/api/internal/discord/events/get-or-create/",
            {"guild_id": "555"},
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 400)

    def test_update_whitelisted_field(self) -> None:
        de = self._make_discord_event()
        c = APIClient()
        resp = c.patch(
            f"/api/internal/discord/events/{de.pk}/",
            {"scheduled_event_id": "999888"},
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 200)
        de.refresh_from_db()
        self.assertEqual(de.scheduled_event_id, "999888")

    def test_update_ignores_non_whitelisted_field(self) -> None:
        """event_id should NOT be updatable — silently ignored."""
        de = self._make_discord_event()
        original_event_id = de.event_id
        c = APIClient()
        c.patch(
            f"/api/internal/discord/events/{de.pk}/",
            {"event_id": 99999, "scheduled_event_id": "aaa"},
            format="json",
            **HEADERS,
        )
        de.refresh_from_db()
        self.assertEqual(de.event_id, original_event_id)  # unchanged
        self.assertEqual(de.scheduled_event_id, "aaa")  # whitelisted field changed

    def test_create_event_log(self) -> None:
        de = self._make_discord_event()
        c = APIClient()
        resp = c.post(
            "/api/internal/discord/event-log/",
            {
                "discord_event_id": de.pk,
                "action": "create_scheduled_event",
                "target_type": "DiscordEvent",
                "success": True,
            },
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 201)

    def test_create_event_log_missing_fields(self) -> None:
        c = APIClient()
        resp = c.post(
            "/api/internal/discord/event-log/",
            {"action": "test"},  # missing discord_event_id, target_type
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 400)


@override_settings(INTERNAL_SERVICE_TOKEN=TOKEN)
class SignupMessageEndpointTest(TestCase):
    def test_create_signup_message(self) -> None:
        org = Organization.objects.create(name="Signup Msg Test Org")
        event = Event.objects.create(
            organization=org,
            scheduled_at="2026-12-01T00:00:00Z",
            name="Signup Msg Test",
            state="signups_open",
        )
        c = APIClient()
        resp = c.post(
            "/api/internal/discord/signup-message/",
            {
                "event_id": event.pk,
                "channel_id": "444555",
                "has_posted": True,
                "message_id": "msg-123",
            },
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 201)
        self.assertTrue(resp.json()["created"])

    def test_update_existing_signup_message(self) -> None:
        org = Organization.objects.create(name="Signup Update Org")
        event = Event.objects.create(
            organization=org,
            scheduled_at="2026-12-01T00:00:00Z",
            name="Signup Update Test",
            state="signups_open",
        )
        DiscordEventMsgSignup.objects.create(
            event=event, channel_id="444555", channel_type="text"
        )
        c = APIClient()
        resp = c.post(
            "/api/internal/discord/signup-message/",
            {
                "event_id": event.pk,
                "channel_id": "444555",
                "has_posted": True,
                "message_id": "updated-msg",
            },
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.json()["created"])

    def test_missing_required_fields(self) -> None:
        c = APIClient()
        resp = c.post(
            "/api/internal/discord/signup-message/",
            {"event_id": 1},  # missing channel_id
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 400)
