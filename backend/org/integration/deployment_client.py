"""Operator-configured deployment receipt client (``PROMOTION_ADAPTOR``).

``PromotionAdaptorClient.record(payload)`` POSTs one frozen outbox payload to
``{base_url}/api/v1/organizations/{org_id}/promotion/contact-receipts`` with the
deployment key. It never raises for an HTTP or transport problem. Redirects are
not followed and environment proxies are ignored. Logs carry the delivery UUID,
status and a fixed reason; never the payload, key or response text. This is the
only org module allowed a raw HTTP client; it never takes an org-configured URL.
"""

import time
from typing import Any

import requests
from django.core.exceptions import ImproperlyConfigured

from common.strict_json import parse_canonical_id
from config.promotion_sync import PromotionAdaptorConfig
from org.integration.receipt_outcome import (
    _PATH,
    MAX_RESPONSE_BYTES,
    OutcomeKind,
    ReceiptOutcome,
    _classify,
    _Invalid,
    _invalid,
)
from org.integration.receipts import canonical_receipt_json
from telemetry.logging import get_logger

log = get_logger(__name__)


class PromotionAdaptorClient:
    def __init__(self, config: PromotionAdaptorConfig) -> None:
        if not config.enabled or not config.base_url or not config.api_key:
            raise ImproperlyConfigured("promotion adaptor dispatch is not enabled")
        self._config = config
        self._session = requests.Session()
        self._session.trust_env = False

    def record(self, payload: dict[str, Any]) -> ReceiptOutcome:
        delivery_id = str(payload["delivery_id"])
        org_id = parse_canonical_id(payload["org_id"])
        if org_id is None:
            raise ValueError("payload org_id is not a canonical id")
        url = self._config.base_url + _PATH.format(org_id=org_id)
        body = canonical_receipt_json(payload).encode("utf-8")
        started = time.monotonic()
        result = self._post(url, body, delivery_id)
        log.info(
            "promo_adaptor_receipt_answered",
            system="org",
            subsystem="integration",
            org_id=org_id,
            delivery_id=delivery_id,
            http_status=result.http_status,
            outcome=result.kind.value,
            reason=result.reason or None,
            duration_ms=round((time.monotonic() - started) * 1000),
        )
        return result

    def _post(self, url: str, body: bytes, delivery_id: str) -> ReceiptOutcome:
        try:
            response = self._session.post(
                url,
                data=body,
                headers={
                    "Authorization": f"Bearer {self._config.api_key}",
                    "Content-Type": "application/json; charset=utf-8",
                    "Accept": "application/json",
                },
                timeout=self._config.timeout,
                allow_redirects=False,
                stream=True,
            )
        except requests.Timeout:
            return ReceiptOutcome(OutcomeKind.RETRYABLE, "timeout", None)
        except requests.ConnectionError:
            return ReceiptOutcome(OutcomeKind.RETRYABLE, "connection_error", None)
        except requests.RequestException:
            return ReceiptOutcome(OutcomeKind.RETRYABLE, "transport_error", None)
        with response:
            status = response.status_code
            try:
                raw = _read_bounded(response)
            except requests.Timeout:
                return ReceiptOutcome(OutcomeKind.RETRYABLE, "timeout", status)
            except requests.RequestException:
                return ReceiptOutcome(OutcomeKind.RETRYABLE, "connection_error", status)
            except _Invalid:
                return _invalid(status)
            return _classify(status, raw, response.headers, delivery_id)


def _read_bounded(response: requests.Response) -> bytes:
    chunks: list[bytes] = []
    size = 0
    for chunk in response.iter_content(chunk_size=16384):
        size += len(chunk)
        if size > MAX_RESPONSE_BYTES:
            raise _Invalid
        chunks.append(chunk)
    return b"".join(chunks)
