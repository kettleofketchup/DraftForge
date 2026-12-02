import time
from dataclasses import FrozenInstanceError
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from common.safe_http.client import request_bytes, request_json
from common.safe_http.permit import OutboundPermit, PermitMismatch
from common.safe_http.types import SafeHttpRequest


class SafeHttpPermitTests(SimpleTestCase):
    def test_missing_permit_cannot_open_pool(self) -> None:
        for send in (request_json, request_bytes):
            with patch("common.safe_http.client.pinned_pool") as pool:
                with self.assertRaises(TypeError):
                    send(
                        SafeHttpRequest(url="https://example.com"),
                        deadline=time.monotonic() + 1,
                    )
                pool.assert_not_called()

    def test_origin_mismatch_precedes_render_and_pool(self) -> None:
        permit = OutboundPermit("https://example.com:443", "org_connection", 1)
        for send in (request_json, request_bytes):
            with (
                patch("common.safe_http.client.pinned_pool") as pool,
                patch("common.safe_http.client._render") as render,
            ):
                with self.assertRaises(PermitMismatch) as caught:
                    send(
                        SafeHttpRequest(url="https://victim.example/path"),
                        permit=permit,
                        deadline=time.monotonic() + 1,
                    )
                self.assertEqual(caught.exception.code, "permit_mismatch")
                pool.assert_not_called()
                render.assert_not_called()

    def test_canonical_origin_accepts_path_and_case(self) -> None:
        permit = OutboundPermit("https://example.com:443", "org_connection", 1)
        with self.assertRaises(FrozenInstanceError):
            permit.origin = "https://other.example:443"
        response = MagicMock(status=200, headers={})
        response.read1.side_effect = [b"{}", b""]
        pool = MagicMock()
        pool.urlopen.return_value = response
        with patch("common.safe_http.client.pinned_pool", return_value=pool):
            result = request_json(
                SafeHttpRequest(url="https://EXAMPLE.com/path"),
                permit=permit,
                deadline=time.monotonic() + 1,
            )
        self.assertEqual(result.status, 200)
        pool.urlopen.assert_called_once()
