"""Classify promotion receipt answers into ``ReceiptOutcome`` values.

Only a 200 whose body is exactly the applied outcome (``status=applied``,
``applied`` and ``durable`` true, canonical ``contact_log_id`` and this
receipt's ``delivery_id``) is ``APPLIED``. A 200 ``already_contacted`` names
existing external evidence. Any other 2xx, malformed body, duplicate key, extra
field or mismatched ``delivery_id`` is ``INVALID_RESPONSE``.
"""

import email.utils
import enum
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from common.strict_json import StrictJSONError, loads_strict, parse_canonical_id

MAX_RESPONSE_BYTES: Final[int] = 256 * 1024
_PATH: Final[str] = "/api/v1/organizations/{org_id}/promotion/contact-receipts"
_NOT_APPLIED_REASONS: Final = frozenset({"writeback_disabled", "dry_run"})
_STORED_KEYS: Final = frozenset(
    {"delivery_id", "status", "applied", "durable", "contact_log_id"}
)
_NOT_APPLIED_KEYS: Final = frozenset(
    {"delivery_id", "status", "reason", "applied", "durable"}
)


class OutcomeKind(enum.StrEnum):
    APPLIED = "applied"
    ALREADY_CONTACTED = "already_contacted"
    NOT_APPLIED = "not_applied"
    MAPPING_REQUIRED = "mapping_required"
    IDEMPOTENCY_CONFLICT = "idempotency_conflict"
    UNAUTHORIZED = "unauthorized"
    FORBIDDEN = "forbidden"
    REJECTED = "rejected"
    RETRYABLE = "retryable"
    INVALID_RESPONSE = "invalid_response"


@dataclass(frozen=True)
class ReceiptOutcome:
    """What the adaptor said about one receipt.

    ``reason`` is a fixed code. ``contact_log_id`` is set only for applied
    and already_contacted. ``retry_after`` is the server's Retry-After in
    seconds, when it sent a usable one.
    """

    kind: OutcomeKind
    reason: str
    http_status: int | None
    contact_log_id: int | None = None
    retry_after: float | None = None


class _Invalid(Exception):
    pass


def _invalid(status: int) -> ReceiptOutcome:
    return ReceiptOutcome(OutcomeKind.INVALID_RESPONSE, "invalid_response", status)


def _classify(
    status: int, raw: bytes, headers: Any, delivery_id: str
) -> ReceiptOutcome:
    if status == 401:
        return ReceiptOutcome(OutcomeKind.UNAUTHORIZED, "adaptor_unauthorized", status)
    if status == 403:
        return ReceiptOutcome(OutcomeKind.FORBIDDEN, "adaptor_forbidden", status)
    if status in (408, 429) or status >= 500:
        reason = {
            408: "timeout",
            429: "rate_limited",
            503: "adaptor_unavailable",
        }.get(status, "server_error")
        return ReceiptOutcome(
            OutcomeKind.RETRYABLE,
            reason,
            status,
            retry_after=_retry_after(headers.get("Retry-After")),
        )
    if status == 200:
        try:
            return _stored_outcome(_object(raw), delivery_id)
        except _Invalid:
            return _invalid(status)
    if status == 409:
        try:
            return _conflict(_object(raw), delivery_id)
        except _Invalid:
            return _invalid(status)
    if 200 <= status < 300:
        return _invalid(status)
    return ReceiptOutcome(OutcomeKind.REJECTED, "adaptor_rejected", status)


def _object(raw: bytes) -> dict[str, Any]:
    try:
        value = loads_strict(raw)
    except StrictJSONError:
        raise _Invalid from None
    if not isinstance(value, dict):
        raise _Invalid
    return value


def _check_delivery(body: dict[str, Any], delivery_id: str) -> None:
    if body.get("delivery_id") != delivery_id:
        raise _Invalid


def _stored_outcome(body: dict[str, Any], delivery_id: str) -> ReceiptOutcome:
    if set(body) != _STORED_KEYS:
        raise _Invalid
    _check_delivery(body, delivery_id)
    contact_log_id = parse_canonical_id(body["contact_log_id"])
    if contact_log_id is None:
        raise _Invalid
    applied, durable = body["applied"], body["durable"]
    if body["status"] == "applied" and applied is True and durable is True:
        return ReceiptOutcome(
            OutcomeKind.APPLIED, "", 200, contact_log_id=contact_log_id
        )
    if body["status"] == "already_contacted" and applied is False and durable is False:
        return ReceiptOutcome(
            OutcomeKind.ALREADY_CONTACTED,
            "already_contacted",
            200,
            contact_log_id=contact_log_id,
        )
    raise _Invalid


def _conflict(body: dict[str, Any], delivery_id: str) -> ReceiptOutcome:
    if "error" in body:
        error = body["error"]
        code = error.get("code") if isinstance(error, dict) else None
        if code == "mapping_required":
            return ReceiptOutcome(OutcomeKind.MAPPING_REQUIRED, "mapping_required", 409)
        if code == "idempotency_conflict":
            return ReceiptOutcome(
                OutcomeKind.IDEMPOTENCY_CONFLICT, "idempotency_conflict", 409
            )
        raise _Invalid
    if set(body) != _NOT_APPLIED_KEYS:
        raise _Invalid
    _check_delivery(body, delivery_id)
    valid = (
        body["status"] == "not_applied"
        and body["reason"] in _NOT_APPLIED_REASONS
        and body["applied"] is False
        and body["durable"] is False
    )
    if not valid:
        raise _Invalid
    return ReceiptOutcome(OutcomeKind.NOT_APPLIED, body["reason"], 409)


def _retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    value = value.strip()
    if value.isascii() and value.isdigit():
        return float(int(value))
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None
    if when is None or when.tzinfo is None:
        return None
    return max(0.0, (when - datetime.now(UTC)).total_seconds())
