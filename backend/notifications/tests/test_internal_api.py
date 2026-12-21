from typing import Any
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from rest_framework.response import Response
from rest_framework.test import APIClient

from discordbot.models import DiscordDM, DMKind, DMStatus
from discordbot.tests.ledger_bridge import ledger_bridge
from notifications.internal_client import (
    plan_deliveries_remote,
    record_results_remote,
)
from notifications.models import DeliveryStatus, MessageDelivery, NotificationPreference
from notifications.schemas import RecipientRef, ResultBody
from notifications.tests.base import NotificationTestCase, make_event, make_user

TOKEN = "notify-internal-token"
HEADERS: dict[str, str] = {"HTTP_X_INTERNAL_TOKEN": TOKEN}
SERIES = "series.signup_reminder"


@override_settings(INTERNAL_SERVICE_TOKEN=TOKEN)
class InternalNotificationsAPITests(NotificationTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.api = APIClient()
        self.plan_url = reverse("internal_notifications_plan")
        self.record_url = reverse("internal_notifications_deliveries")

    def _plan(self, **overrides: Any) -> Response:
        body: dict[str, Any] = {
            "message_key": SERIES,
            "recipients": [{"user_id": self.user.pk}],
            "organization_id": self.org.pk,
            **overrides,
        }
        return self.api.post(self.plan_url, body, format="json", **HEADERS)

    def test_urls_mounted(self) -> None:
        self.assertEqual(self.plan_url, "/api/internal/notifications/plan/")
        self.assertEqual(self.record_url, "/api/internal/notifications/deliveries/")

    def test_requires_internal_token(self) -> None:
        resp = self.api.post(
            self.plan_url,
            {"message_key": SERIES, "recipients": [{"user_id": self.user.pk}]},
            format="json",
        )
        self.assertEqual(resp.status_code, 403)
        resp = self.api.patch(
            self.record_url,
            {"results": [{"delivery_id": 1, "status": "sent"}]},
            format="json",
            HTTP_X_INTERNAL_TOKEN="wrong",
        )
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(MessageDelivery.objects.exists())

    def test_wrong_methods_rejected(self) -> None:
        self.assertEqual(self.api.get(self.plan_url, **HEADERS).status_code, 405)
        self.assertEqual(
            self.api.post(self.record_url, {}, format="json", **HEADERS).status_code,
            405,
        )

    def test_invalid_bodies(self) -> None:
        for overrides in (
            {"message_key": "nope.nope"},
            {"recipients": []},
            {"recipients": [{}]},
            {"recipients": [{"user_id": i} for i in range(101)]},
            {"recipients": [{"discord_id": "not-a-snowflake"}]},
            {"message_key": "event.start_mention"},
        ):
            with self.subTest(overrides=overrides):
                self.assertEqual(self._plan(**overrides).status_code, 400)
        resp = self.api.patch(
            self.record_url,
            {"results": [{"delivery_id": 1, "status": "bogus"}]},
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 400)

    def test_plan_by_user_id_discord_id_and_unknown(self) -> None:
        other = make_user()
        event = make_event(self.org, self.user)
        resp = self._plan(
            recipients=[
                {"user_id": self.user.pk},
                {"discord_id": other.discordId},
                {"discord_id": "123"},
                {"user_id": 9_999_999},
            ],
            event_id=event.pk,
            dedupe_scope=f"series.signup_reminder:{event.pk}",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(
            (data["essential"], data["dm_fallback_ephemeral"]), (False, True)
        )
        items = data["items"]
        self.assertEqual([i["index"] for i in items], [0, 1, 2, 3])
        self.assertEqual(
            [(i["user_id"], i["outcome"]) for i in items],
            [
                (self.user.pk, "send"),
                (other.pk, "send"),
                (None, "unknown_recipient"),
                (9_999_999, "unknown_recipient"),
            ],
        )
        self.assertEqual(items[1]["discord_user_id"], other.discordId)
        self.assertEqual(MessageDelivery.objects.filter(event_id=event.pk).count(), 2)

    def test_opt_out_suppressed_and_essential_bypasses(self) -> None:
        NotificationPreference.objects.create(
            user=self.user, scope="group:series_updates", opted_out=True
        )
        [item] = self._plan().json()["items"]
        self.assertEqual(item["outcome"], "suppressed_opt_out")
        NotificationPreference.objects.create(
            user=self.user, scope="group:roster_changes", opted_out=True
        )
        data = self._plan(message_key="rsvp.promotion").json()
        self.assertTrue(data["essential"])
        self.assertEqual(data["items"][0]["outcome"], "send")

    def test_event_supplies_the_org_when_none_is_sent(self) -> None:
        event = make_event(self.org, self.user)
        resp = self._plan(
            message_key="rsvp.signup_receipt", organization_id=None, event_id=event.pk
        )
        self.assertEqual(resp.status_code, 200)
        row = MessageDelivery.objects.get()
        self.assertEqual((row.organization_id, row.event_id), (self.org.pk, event.pk))

    def test_missing_event_is_dropped(self) -> None:
        resp = self._plan(message_key="rsvp.signup_receipt", event_id=9_999_999)
        self.assertEqual(resp.status_code, 200)
        row = MessageDelivery.objects.get()
        self.assertEqual((row.organization_id, row.event_id), (self.org.pk, None))

    def test_dedupe_duplicate_carries_existing_status_and_decision(self) -> None:
        self._plan(dedupe_scope="s:1")
        [item] = self._plan(dedupe_scope="s:1").json()["items"]
        self.assertEqual(
            (item["outcome"], item["existing_status"], item["decision"]),
            ("duplicate", "pending", "send"),
        )

    def test_record_links_ledger_and_stores_50007(self) -> None:
        [sent, failed] = [
            i["delivery_id"]
            for i in self._plan(
                recipients=[{"user_id": self.user.pk}, {"user_id": make_user().pk}]
            ).json()["items"]
        ]
        ledger = DiscordDM.objects.create(
            kind=DMKind.SIGNUP_REMINDER,
            idempotency_key="notify-api-1",
            status=DMStatus.SENT,
        )
        resp = self.api.patch(
            self.record_url,
            {
                "results": [
                    {"delivery_id": sent, "status": "sent", "dm_id": ledger.pk},
                    {
                        "delivery_id": failed,
                        "status": "failed",
                        "error_code": 50007,
                        "http_status": 403,
                    },
                    {"delivery_id": sent, "status": "pending"},
                ]
            },
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.json(), {"updated": 2, "ignored": 1})
        rows = MessageDelivery.objects.in_bulk([sent, failed])
        self.assertEqual((rows[sent].status, rows[sent].dm_id), ("sent", ledger.pk))
        self.assertEqual(
            (rows[failed].status, rows[failed].error_code), ("failed", 50007)
        )


class InternalClientTests(NotificationTestCase):
    def test_round_trip_through_bridge(self) -> None:
        with ledger_bridge():
            plan = plan_deliveries_remote(
                SERIES,
                [RecipientRef(user_id=self.user.pk)],
                organization_id=self.org.pk,
                dedupe_scope="client:1",
            )
            assert plan is not None
            [item] = plan.items
            assert item.delivery_id is not None
            summary = record_results_remote(
                [ResultBody(delivery_id=item.delivery_id, status=DeliveryStatus.SENT)]
            )
        self.assertEqual(summary is not None and summary.updated, 1)
        self.assertEqual(MessageDelivery.objects.get().status, "sent")

    @mock.patch("notifications.internal_client.time.sleep")
    @mock.patch("notifications.internal_client.transport.post", return_value=None)
    def test_plan_retries_only_with_dedupe_scope(
        self, post: mock.MagicMock, _sleep: mock.MagicMock
    ) -> None:
        refs = [RecipientRef(user_id=1)]
        self.assertIsNone(plan_deliveries_remote(SERIES, refs, organization_id=None))
        self.assertEqual(post.call_count, 1)
        self.assertIsNone(
            plan_deliveries_remote(
                SERIES, refs, organization_id=None, dedupe_scope="x:1"
            )
        )
        self.assertEqual(post.call_count, 4)

    @mock.patch("notifications.internal_client.time.sleep")
    @mock.patch("notifications.internal_client.transport.patch")
    def test_record_retries_5xx(
        self, patch: mock.MagicMock, _sleep: mock.MagicMock
    ) -> None:
        patch.return_value = mock.MagicMock(status_code=503)
        self.assertIsNone(
            record_results_remote([ResultBody(delivery_id=1, status="sent")])
        )
        self.assertEqual(patch.call_count, 3)
