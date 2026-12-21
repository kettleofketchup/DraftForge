from unittest.mock import MagicMock, patch

import requests
from django.test import SimpleTestCase

from common.internal_client import transport


class InternalDeleteTests(SimpleTestCase):
    @patch("common.internal_client.transport.requests.delete")
    def test_delete_uses_internal_auth_and_timeout(self, delete: MagicMock) -> None:
        response = requests.Response()
        response.status_code = 204
        delete.return_value = response
        with patch.dict("os.environ", {"INTERNAL_SERVICE_TOKEN": "test-token"}):
            self.assertIs(transport.delete("/resource/1/"), response)
        delete.assert_called_once_with(
            f"{transport.INTERNAL_API_URL}/resource/1/",
            headers={
                "X-Internal-Token": "test-token",
                "Content-Type": "application/json",
            },
            timeout=transport.TIMEOUT,
        )

    @patch("common.internal_client.transport.log_http_error")
    @patch("common.internal_client.transport.requests.delete")
    def test_delete_returns_http_error_response(
        self, delete: MagicMock, log_error: MagicMock
    ) -> None:
        response = requests.Response()
        response.status_code = 409
        response._content = b"x" * 250
        delete.return_value = response
        self.assertIs(transport.delete("/resource/1/"), response)
        log_error.assert_called_once_with("DELETE", "/resource/1/", 409, "x" * 200)

    @patch("common.internal_client.transport.log_network_error")
    @patch("common.internal_client.transport.requests.delete")
    def test_delete_returns_none_on_network_error(
        self, delete: MagicMock, log_error: MagicMock
    ) -> None:
        error = requests.ConnectionError("unavailable")
        delete.side_effect = error
        self.assertIsNone(transport.delete("/resource/1/"))
        log_error.assert_called_once_with("DELETE", "/resource/1/", error)
