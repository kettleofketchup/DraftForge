import os
from unittest.mock import MagicMock, patch

import requests
from django.test import TestCase, override_settings
from structlog.contextvars import bind_contextvars, clear_contextvars

from common.internal_client.transport import get, headers, post
from common.internal_client.transport import patch as patch_request


class InternalClientHeadersTest(TestCase):
    def test_headers_include_token(self) -> None:
        with patch.dict(os.environ, {"INTERNAL_SERVICE_TOKEN": "my-token"}):
            h = headers()
        self.assertEqual(h["X-Internal-Token"], "my-token")
        self.assertEqual(h["Content-Type"], "application/json")

    def test_headers_with_empty_token(self) -> None:
        with patch.dict(os.environ, {"INTERNAL_SERVICE_TOKEN": ""}):
            h = headers()
        self.assertEqual(h["X-Internal-Token"], "")

    def test_headers_omit_interaction_id_when_unbound(self) -> None:
        clear_contextvars()
        self.assertNotIn("X-Discord-Interaction-ID", headers())

    def test_headers_carry_bound_interaction_id(self) -> None:
        bind_contextvars(interaction_id=777)
        try:
            self.assertEqual(headers()["X-Discord-Interaction-ID"], "777")
        finally:
            clear_contextvars()


class InternalClientPostTest(TestCase):
    @patch("common.internal_client.transport.requests.post")
    @override_settings(INTERNAL_SERVICE_TOKEN="t")
    def test_post_calls_correct_url(self, mock_post: MagicMock) -> None:
        mock_post.return_value = MagicMock(ok=True, status_code=201)

        post("/discord/message-log/", {"channel_id": "123"})
        args, kwargs = mock_post.call_args
        self.assertIn("/discord/message-log/", args[0])
        self.assertEqual(kwargs["json"]["channel_id"], "123")
        self.assertEqual(kwargs["timeout"], 30)

    @patch("common.internal_client.transport.requests.post")
    @override_settings(INTERNAL_SERVICE_TOKEN="t")
    def test_post_returns_none_on_exception(self, mock_post: MagicMock) -> None:
        mock_post.side_effect = requests.RequestException("timeout")

        result = post("/test/", {})
        self.assertIsNone(result)

    @patch("common.internal_client.transport.requests.post")
    @override_settings(INTERNAL_SERVICE_TOKEN="t")
    def test_post_returns_response_on_error_status(self, mock_post: MagicMock) -> None:
        """Non-200 returns the response (not None) — caller decides."""
        mock_post.return_value = MagicMock(
            ok=False, status_code=400, text="bad request"
        )

        result = post("/test/", {})
        self.assertIsNotNone(result)
        self.assertEqual(result.status_code, 400)


class InternalClientPatchTest(TestCase):
    @patch("common.internal_client.transport.requests.patch")
    @override_settings(INTERNAL_SERVICE_TOKEN="t")
    def test_patch_calls_correct_url(self, mock_patch: MagicMock) -> None:
        mock_patch.return_value = MagicMock(ok=True, status_code=200)

        patch_request("/discord/events/5/", {"scheduled_event_id": "999"})
        args, kwargs = mock_patch.call_args
        self.assertIn("/discord/events/5/", args[0])
        self.assertEqual(kwargs["json"]["scheduled_event_id"], "999")

    @patch("common.internal_client.transport.requests.patch")
    @override_settings(INTERNAL_SERVICE_TOKEN="t")
    def test_patch_returns_none_on_exception(self, mock_patch: MagicMock) -> None:
        mock_patch.side_effect = requests.RequestException("connection refused")

        result = patch_request("/test/", {})
        self.assertIsNone(result)


class InternalClientGetTest(TestCase):
    @patch("common.internal_client.transport.requests.get")
    @override_settings(INTERNAL_SERVICE_TOKEN="t")
    def test_get_calls_correct_url(self, mock_get: MagicMock) -> None:
        mock_get.return_value = MagicMock(ok=True, status_code=200)

        get("/events/1/")
        args, kwargs = mock_get.call_args
        self.assertIn("/events/1/", args[0])
