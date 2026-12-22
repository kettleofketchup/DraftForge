from unittest.mock import MagicMock, patch

import requests
from django.test import TestCase

from common.internal_client.transport import InternalAPIUnavailable
from events.internal_client import get_event_signups, transition_event_state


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


class EventsClientPathTest(TestCase):
    """Events client calls hit the right internal paths."""

    @patch("common.internal_client.transport.post")
    def test_transition_event_state(self, mock_post: MagicMock) -> None:
        mock_post.return_value = MagicMock(ok=True)
        transition_event_state(1, "signups_open")
        mock_post.assert_called_once_with(
            "/events/1/transition/",
            {"state": "signups_open"},
        )
