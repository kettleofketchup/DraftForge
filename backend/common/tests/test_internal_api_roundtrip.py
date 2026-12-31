import os
from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings

from common.internal_client import transport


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
