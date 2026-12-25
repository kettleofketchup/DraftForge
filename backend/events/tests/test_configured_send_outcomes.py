"""Configured-channel task results and logs per send outcome."""

import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import requests
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate
from structlog.testing import capture_logs

from common.internal_api.auth import InternalServiceUser
from discordbot.delivery_types import ClaimResult
from discordbot.internal_client import discord_state
from discordbot.internal_message_log_views import sweep_stale_discord_leases
from discordbot.models import DiscordEvent, DiscordEventLog, DiscordMessageLog
from discordbot.utils import DISCORD_API_BASE
from events.models import Event
from events.tasks import (
    fire_event_reminder,
    send_attendance_reminder,
    send_new_event_notification,
    send_profile_reminder,
    send_subscriber_notifications,
)
from events.tests._internal_client_orm import DiscordTestMixin
from events.tests.base import EventTestCase
from events.tests.test_discord_tasks import (
    CheckEventRemindersTaskTest,
    _DiscordTaskTestCase,
)

CHANNEL = "100000000000000001"
GUILD = "200000000000000001"
MESSAGE = "100000000000000002"


def _response(status: int, payload: object) -> requests.Response:
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(payload).encode()
    return result


Sender = Callable[[int], str]

# (name, task, lease source, delivered-result prefix)
SENDERS: list[tuple[str, Sender, str, str]] = [
    (
        "attendance",
        send_attendance_reminder,
        "attendance_reminder",
        "Sent attendance reminder",
    ),
    ("profile", send_profile_reminder, "profile_reminder", "Sent profile reminder"),
    ("new_event", send_new_event_notification, "new_event", "Notified new event"),
    (
        "fire_attendance",
        lambda pk: fire_event_reminder(pk, "confirm_attendance"),
        "attendance_reminder",
        "Fired confirm_attendance",
    ),
    (
        "fire_profile",
        lambda pk: fire_event_reminder(pk, "profile_reminder"),
        "profile_reminder",
        "Fired profile_reminder",
    ),
]


class _ConfiguredSendCase(DiscordTestMixin, EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.org.discord_server_id = GUILD
        self.org.save()
        self.post: Callable[[], requests.Response] = lambda: _response(
            201, {"id": MESSAGE}
        )
        self.http: MagicMock = self.enterContext(
            patch("discordbot.utils.requests.request", side_effect=self.request)
        )
        self.enterContext(patch("discordbot.utils._acquire_rate_limit_token"))

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        if method == "GET":
            self.assertEqual(url, f"{DISCORD_API_BASE}/channels/{CHANNEL}")
            return _response(200, {"id": CHANNEL, "guild_id": GUILD, "type": 0})
        return self.post()

    def event_for_send(self) -> Event:
        return self.make_event(
            name="Synthetic Event",
            discord_announcement=False,
            discord_announcement_channel_id=CHANNEL,
            discord_confirm_attendance=True,
            discord_profile_reminder=True,
        )

    def posts(self) -> list[Any]:
        return [c for c in self.http.call_args_list if c.args[0] == "POST"]


class ConfiguredSendOutcomeTest(_ConfiguredSendCase):
    def run_each(
        self,
        check: Callable[[str, str, str, list[dict]], None],
        prepare: Callable[[Event, str], None] | None = None,
    ) -> None:
        for name, sender, source, delivered in SENDERS:
            with self.subTest(sender=name):
                self.http.reset_mock()
                event = self.event_for_send()
                self.current_event = event
                if prepare is not None:
                    prepare(event, source)
                with capture_logs() as logs:
                    result = sender(event.pk)
                check(result, source, delivered, logs)

    @staticmethod
    def events(logs: list[dict], name: str) -> list[dict]:
        return [entry for entry in logs if entry["event"] == name]

    def assert_not_delivered(
        self,
        logs: list[dict],
        source: str,
        *,
        level: str,
        reason: str,
        status: int | None = None,
    ) -> dict:
        self.assertEqual(self.events(logs, "configured_send_lease_held"), [])
        (entry,) = self.events(logs, "configured_send_not_delivered")
        self.assertEqual(entry["log_level"], level)
        self.assertEqual(entry["reason"], reason)
        self.assertEqual(entry["source"], source)
        self.assertEqual(entry["system"], "events")
        self.assertEqual(entry["subsystem"], "tasks")
        self.assertEqual(entry.get("status"), status)
        return entry

    def test_delivered(self) -> None:
        def check(result: str, source: str, delivered: str, logs: list) -> None:
            self.assertTrue(result.startswith(delivered), result)
            self.assertEqual(len(self.posts()), 1)
            self.assertEqual(self.events(logs, "configured_send_not_delivered"), [])
            self.assertEqual(self.events(logs, "configured_send_lease_held"), [])
            self.assertTrue(
                DiscordMessageLog.objects.get(
                    source=source, source_id=self.current_event.pk
                ).success
            )

        self.run_each(check)

    def test_lease_held_by_another_worker(self) -> None:
        # Fire's pre-check sees the pending row; patch it to hit the claim race.
        self.enterContext(
            patch("events.tasks.check_message_log_exists", return_value=False)
        )

        def prepare(event: Event, source: str) -> None:
            DiscordMessageLog.objects.create(
                source=source,
                source_id=event.pk,
                success=None,
                claimed_at=timezone.now(),
                channel_id=CHANNEL,
                embed_data={},
            )

        def check(result: str, source: str, delivered: str, logs: list) -> None:
            self.assertTrue(result.endswith(": lease held by another worker"), result)
            self.assertEqual(self.posts(), [])
            (entry,) = self.events(logs, "configured_send_lease_held")
            self.assertEqual(entry["log_level"], "info")
            self.assertEqual(entry["reason"], "lease_held_by_another_worker")
            self.assertEqual(entry["source"], source)
            self.assertEqual(self.events(logs, "configured_send_not_delivered"), [])
            self.assertFalse(DiscordEventLog.objects.exists())

        self.run_each(check, prepare)

    def test_unauthorized_is_send_failure(self) -> None:
        self.post = lambda: _response(401, {"message": "401: Unauthorized"})

        def check(result: str, source: str, delivered: str, logs: list) -> None:
            self.assertNotIn("lease held", result)
            self.assertIn("send failed (auth, status 401)", result)
            entry = self.assert_not_delivered(
                logs, source, level="error", reason="send_failed", status=401
            )
            self.assertEqual(entry["category"], "auth")
            row = DiscordMessageLog.objects.get(
                source=source, source_id=self.current_event.pk
            )
            self.assertIs(row.success, False)

        self.run_each(check)

    def test_server_error_is_send_failure(self) -> None:
        self.post = lambda: _response(503, {"message": "unavailable"})

        def check(result: str, source: str, delivered: str, logs: list) -> None:
            self.assertIn("send failed (http_error, status 503)", result)
            self.assert_not_delivered(
                logs, source, level="error", reason="send_failed", status=503
            )

        self.run_each(check)

    def test_timeout_is_uncertain(self) -> None:
        def timeout() -> requests.Response:
            raise requests.Timeout("read timed out")

        self.post = timeout

        def check(result: str, source: str, delivered: str, logs: list) -> None:
            self.assertIn("send outcome uncertain (transport)", result)
            self.assert_not_delivered(
                logs, source, level="warning", reason="send_uncertain"
            )

        self.run_each(check)

    def test_claim_unavailable_is_not_lease_held(self) -> None:
        self.enterContext(
            patch(
                "discordbot.utils.internal_client.claim_discord_message_log_result",
                return_value=ClaimResult("unavailable"),
            )
        )

        def check(result: str, source: str, delivered: str, logs: list) -> None:
            self.assertIn("message log unavailable", result)
            self.assertEqual(self.posts(), [])
            self.assert_not_delivered(
                logs, source, level="warning", reason="lease_unavailable"
            )

        self.run_each(check)

    def test_fired_failure_records_failed_activity(self) -> None:
        self.post = lambda: _response(401, {"message": "401: Unauthorized"})
        event = self.event_for_send()

        result = fire_event_reminder(event.pk, "confirm_attendance")

        self.assertTrue(result.startswith("Failed to fire confirm_attendance"))
        entry = DiscordEventLog.objects.get(
            discord_event=DiscordEvent.objects.get(event=event)
        )
        self.assertFalse(entry.success)
        self.assertIsNotNone(entry.message_log_id)


class PendingLeaseRecoveryTest(_ConfiguredSendCase):
    def pending(self, event: Event, age: timedelta) -> None:
        DiscordMessageLog.objects.create(
            source="attendance_reminder",
            source_id=event.pk,
            success=None,
            claimed_at=timezone.now() - age,
            channel_id=CHANNEL,
            embed_data={},
        )

    def sweep(self) -> int:
        request = APIRequestFactory().post(
            "/api/internal/discord/sweep-stale-leases/",
            {"pending_threshold_minutes": 5},
            format="json",
        )
        force_authenticate(request, user=InternalServiceUser())
        return sweep_stale_discord_leases(request).data["pending_swept"]

    def test_fresh_pending_lease_blocks_fire_and_beat(self) -> None:
        event = self.event_for_send()
        self.pending(event, timedelta(minutes=1))

        self.assertEqual(self.sweep(), 0)
        self.assertTrue(
            discord_state.check_message_log_exists("attendance_reminder", event.pk)
        )
        result = fire_event_reminder(event.pk, "confirm_attendance")
        self.assertTrue(result.startswith("Already fired or in progress"), result)
        self.assertIn("lease held", send_attendance_reminder(event.pk))
        self.assertEqual(self.posts(), [])

    def test_stale_pending_lease_is_swept_and_reclaimed(self) -> None:
        event = self.event_for_send()
        self.pending(event, timedelta(minutes=10))
        self.assertTrue(
            discord_state.check_message_log_exists("attendance_reminder", event.pk)
        )

        self.assertEqual(self.sweep(), 1)

        self.assertFalse(
            discord_state.check_message_log_exists("attendance_reminder", event.pk)
        )
        result = fire_event_reminder(event.pk, "confirm_attendance")
        self.assertTrue(result.startswith("Fired confirm_attendance"), result)
        self.assertEqual(len(self.posts()), 1)
        row = DiscordMessageLog.objects.get(
            source="attendance_reminder", source_id=event.pk
        )
        self.assertTrue(row.success)


class SubscriberNotificationLeaseTest(_DiscordTaskTestCase):
    def setUp(self) -> None:
        super().setUp()
        CheckEventRemindersTaskTest._arm_signup_reminder(self)

    def run_with_claim(self, claim: ClaimResult) -> tuple[str, list[dict]]:
        with (
            patch("events.tasks.claim_discord_message_log_result", return_value=claim),
            patch("notifications.dispatch.send_dm") as send_dm,
            capture_logs() as logs,
        ):
            result = send_subscriber_notifications(self.event.pk)
        send_dm.assert_not_called()
        return result, logs

    def test_lease_held(self) -> None:
        result, logs = self.run_with_claim(ClaimResult("held"))

        self.assertIn("lease held by another worker", result)
        (entry,) = [e for e in logs if e["event"] == "signup_reminder_lease_held"]
        self.assertEqual(entry["log_level"], "info")
        self.assertEqual(entry["reason"], "lease_held_by_another_worker")

    def test_claim_unavailable(self) -> None:
        result, logs = self.run_with_claim(ClaimResult("unavailable"))

        self.assertIn("message log unavailable", result)
        self.assertNotIn("lease held", result)
        self.assertFalse(
            [e for e in logs if e["event"] == "signup_reminder_lease_held"]
        )
        (entry,) = [
            e for e in logs if e["event"] == "signup_reminder_lease_unavailable"
        ]
        self.assertEqual(entry["log_level"], "warning")
        self.assertEqual(entry["reason"], "lease_unavailable")
