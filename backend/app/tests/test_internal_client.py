import os
from unittest.mock import MagicMock, patch

import requests
from django.test import TestCase, override_settings

from common.internal_client import transport
from common.internal_client.transport import InternalAPIUnavailable
from discordbot.internal_client import discord_state
from discordbot.internal_client.discord_state import (
    create_event_log,
    create_message_log,
    update_discord_event,
)
from events.internal_client import get_event_signups, transition_event_state


class ClaimResultTest(TestCase):
    def test_claim_result_conflict_vs_unavailable(self) -> None:
        kwargs = {
            "source": "synthetic",
            "source_id": 1,
            "channel_id": "100000000000000001",
            "embed_data": {},
        }
        for status, body, kind, log_id in (
            (201, b'{"id": 7}', "claimed", 7),
            (409, b"{}", "held", None),
            (500, b"{}", "unavailable", None),
            (200, b'{"id": 7}', "unavailable", None),
            (201, b"[]", "unavailable", None),
            (201, b"{}", "unavailable", None),
            (201, b'{"id": true}', "unavailable", None),
            (201, b"not json", "unavailable", None),
            (None, b"", "unavailable", None),
        ):
            with self.subTest(status=status, body=body):
                resp = None
                if status is not None:
                    resp = requests.Response()
                    resp.status_code = status
                    resp._content = body
                with patch("common.internal_client.transport.post", return_value=resp):
                    result = discord_state.claim_discord_message_log_result(**kwargs)
                    self.assertEqual(result.kind, kind)
                    self.assertEqual(result.log_id, log_id)
                    self.assertEqual(
                        discord_state.claim_discord_message_log(**kwargs), log_id
                    )


class GetEventSignupsUnavailableTest(TestCase):
    """A failed signup read must raise, never look like an empty list."""

    @patch("common.internal_client.transport.requests.get")
    def test_error_status_raises(self, mock_get: MagicMock) -> None:
        resp = requests.Response()
        resp.status_code = 500
        resp._content = b"boom"
        mock_get.return_value = resp

        with self.assertRaises(InternalAPIUnavailable):
            get_event_signups(1)

    @patch("common.internal_client.transport.requests.get")
    def test_network_error_raises(self, mock_get: MagicMock) -> None:
        mock_get.side_effect = requests.ConnectionError("refused")

        with self.assertRaises(InternalAPIUnavailable):
            get_event_signups(1)

    @patch("common.internal_client.transport.requests.get")
    def test_empty_ok_response_is_an_empty_list(self, mock_get: MagicMock) -> None:
        resp = requests.Response()
        resp.status_code = 200
        resp._content = b"[]"
        mock_get.return_value = resp

        self.assertEqual(get_event_signups(1), [])


class InternalClientConvenienceTest(TestCase):
    """Test that convenience functions call the right paths."""

    @patch("common.internal_client.transport.post")
    def test_create_message_log(self, mock_post):
        mock_post.return_value = MagicMock(ok=True)
        create_message_log(channel_id="123", source="test", source_id=1)
        mock_post.assert_called_once_with(
            "/discord/message-log/",
            {"channel_id": "123", "source": "test", "source_id": 1},
        )

    @patch("common.internal_client.transport.post")
    def test_create_event_log(self, mock_post):
        mock_post.return_value = MagicMock(ok=True)
        create_event_log(discord_event_id=5, action="test", target_type="X")
        mock_post.assert_called_once_with(
            "/discord/event-log/",
            {"discord_event_id": 5, "action": "test", "target_type": "X"},
        )

    @patch("common.internal_client.transport.patch")
    def test_update_discord_event(self, mock_patch):
        mock_patch.return_value = MagicMock(ok=True)
        update_discord_event(5, scheduled_event_id="999")
        mock_patch.assert_called_once_with(
            "/discord/events/5/",
            {"scheduled_event_id": "999"},
        )

    @patch("common.internal_client.transport.post")
    def test_transition_event_state(self, mock_post):
        mock_post.return_value = MagicMock(ok=True)
        transition_event_state(1, "signups_open")
        mock_post.assert_called_once_with(
            "/events/1/transition/",
            {"state": "signups_open"},
        )


class InternalClientAuthRoundTripTest(TestCase):
    """The client's request, served by the real internal view and auth class."""

    def _serve(
        self,
        url: str,
        params: dict | None = None,
        headers: dict | None = None,
        timeout: int | None = None,
    ) -> MagicMock:
        path = "/api/internal" + url.removeprefix(transport.INTERNAL_API_URL)
        resp = self.client.get(path, data=params or {}, headers=headers)
        return MagicMock(
            ok=resp.status_code < 400,
            status_code=resp.status_code,
            text=resp.content.decode(),
        )

    def _status_with(self, client_token: str, server_token: str) -> int:
        with (
            patch.dict(os.environ, {"INTERNAL_SERVICE_TOKEN": client_token}),
            override_settings(INTERNAL_SERVICE_TOKEN=server_token),
            patch(
                "common.internal_client.transport.requests.get", side_effect=self._serve
            ),
        ):
            return transport.get("/steam/tracked-leagues/").status_code

    def test_matching_token_is_accepted(self) -> None:
        self.assertEqual(self._status_with("shared-token", "shared-token"), 200)

    def test_unset_token_on_both_sides_is_rejected(self) -> None:
        self.assertEqual(self._status_with("", ""), 403)

    def test_mismatched_token_is_rejected(self) -> None:
        self.assertEqual(self._status_with("worker-token", "backend-token"), 403)
