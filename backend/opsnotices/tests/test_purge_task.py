from datetime import timedelta
from typing import Any
from unittest import mock

from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from structlog.testing import capture_logs

import app.internal_client as internal_client
from events.tests.base import EventTestCase
from lobby.tests.test_beat_schedule import beat_schedule
from opsnotices.models import OpsNotice
from opsnotices.registry import isolated_registry
from opsnotices.services import RETENTION_MIN, emit_notice
from opsnotices.tasks import purge_expired_ops_notices
from opsnotices.tests.types import register_test_types

TOKEN = "test-internal-token"
TASK = "opsnotices.tasks.purge_expired_ops_notices"
BEAT_ENTRY = "purge-ops-notices-nightly"


@override_settings(INTERNAL_SERVICE_TOKEN=TOKEN)
class InternalPurgeEndpointTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(isolated_registry())
        register_test_types()
        self.client = APIClient()
        self.url = reverse("internal_ops_notice_purge")

    def _log_notice(self, member_id: int, age: timedelta) -> OpsNotice:
        payload: dict[str, Any] = {"member_id": member_id, "reason": "late"}
        notice = emit_notice("test.log", payload, organization=self.org)
        assert notice is not None
        OpsNotice.objects.filter(pk=notice.pk).update(last_seen_at=timezone.now() - age)
        return notice

    def test_requires_internal_token(self) -> None:
        old = self._log_notice(1, RETENTION_MIN + timedelta(days=1))
        self.assertIn(self.client.post(self.url, {}).status_code, (401, 403))
        self.assertTrue(OpsNotice.objects.filter(pk=old.pk).exists())

    def test_purges_at_retention_minimum(self) -> None:
        old = self._log_notice(1, RETENTION_MIN + timedelta(days=1))
        recent = self._log_notice(2, RETENTION_MIN - timedelta(days=1))

        resp = self.client.post(
            self.url, {}, format="json", HTTP_X_INTERNAL_TOKEN=TOKEN
        )

        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json(), {"deleted": 1, "older_than_days": 365})
        self.assertFalse(OpsNotice.objects.filter(pk=old.pk).exists())
        self.assertTrue(OpsNotice.objects.filter(pk=recent.pk).exists())


class PurgeTaskTests(SimpleTestCase):
    def test_task_calls_internal_api(self) -> None:
        with mock.patch(
            "opsnotices.tasks.purge_ops_notices",
            return_value={"deleted": 3, "older_than_days": 365},
        ) as call:
            purge_expired_ops_notices()
        call.assert_called_once_with()

    def test_task_logs_failure(self) -> None:
        with (
            mock.patch("opsnotices.tasks.purge_ops_notices", return_value=None),
            capture_logs() as logs,
        ):
            purge_expired_ops_notices()
        self.assertEqual(
            [(e["event"], e["system"], e["subsystem"]) for e in logs],
            [("ops_notice_purge_failed", "opsnotices", "retention")],
        )

    def test_client_posts_to_purge_endpoint(self) -> None:
        response = mock.Mock(ok=True)
        response.json.return_value = {"deleted": 0, "older_than_days": 365}
        with mock.patch.object(
            internal_client.transport, "post", return_value=response
        ) as post:
            result = internal_client.purge_ops_notices()
        post.assert_called_once_with("/ops-notices/purge/", {})
        self.assertEqual(result, {"deleted": 0, "older_than_days": 365})

    def test_client_returns_none_on_failure(self) -> None:
        with mock.patch.object(internal_client.transport, "post", return_value=None):
            self.assertIsNone(internal_client.purge_ops_notices())

    def test_task_name(self) -> None:
        self.assertEqual(purge_expired_ops_notices.name, TASK)

    def test_nightly_entry_in_both_schedules(self) -> None:
        for filename in ("celery.py", "celery_light.py"):
            with self.subTest(filename=filename):
                self.assertEqual(beat_schedule(filename)[BEAT_ENTRY]["task"], TASK)
