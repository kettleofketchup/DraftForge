from unittest.mock import MagicMock, patch

import requests
from django.test import TestCase

from discordbot.internal_client import discord_state
from discordbot.internal_client.discord_state import (
    create_event_log,
    create_message_log,
    update_discord_event,
)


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


class DiscordStateClientPathTest(TestCase):
    """Discord state client calls hit the right internal paths."""

    @patch("common.internal_client.transport.post")
    def test_create_message_log(self, mock_post: MagicMock) -> None:
        mock_post.return_value = MagicMock(ok=True)
        create_message_log(channel_id="123", source="test", source_id=1)
        mock_post.assert_called_once_with(
            "/discord/message-log/",
            {"channel_id": "123", "source": "test", "source_id": 1},
        )

    @patch("common.internal_client.transport.post")
    def test_create_event_log(self, mock_post: MagicMock) -> None:
        mock_post.return_value = MagicMock(ok=True)
        create_event_log(discord_event_id=5, action="test", target_type="X")
        mock_post.assert_called_once_with(
            "/discord/event-log/",
            {"discord_event_id": 5, "action": "test", "target_type": "X"},
        )

    @patch("common.internal_client.transport.patch")
    def test_update_discord_event(self, mock_patch: MagicMock) -> None:
        mock_patch.return_value = MagicMock(ok=True)
        update_discord_event(5, scheduled_event_id="999")
        mock_patch.assert_called_once_with(
            "/discord/events/5/",
            {"scheduled_event_id": "999"},
        )
