import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Literal
from uuid import UUID, uuid4

from django.db import OperationalError, transaction
from django.db import connection as database
from django.db.models import Q
from pydantic import BaseModel, ConfigDict, StrictBool, ValidationError
from rest_framework.exceptions import PermissionDenied

from app.models import CustomUser
from common.safe_http.client import SafeHttpError, request_bytes
from common.safe_http.limits import MAX_REQUEST_BODY_BYTES
from common.safe_http.origin import InvalidOriginError, canonical_origin
from common.safe_http.types import SafeHttpRawResponse, SafeHttpRequest
from org.api_connections.authority import (
    ConnectionAuthorityLost,
    assert_connection_authority,
)
from org.api_connections.crypto import CredentialError, open_credential
from org.api_connections.push import retry_delay
from org.api_connections.runs import lock_organization, outbound_busy
from org.api_connections.survey_capability import survey_export_available
from org.api_connections.types import SurveyPushConfig
from org.feature_errors import require_org_admin
from org.models import OrgApiConnection
from surveys.models import SurveyExport
from surveys.types import SurveyConflict

BODY_LIMIT = MAX_REQUEST_BODY_BYTES


class ExportHold(ValueError):
    def __init__(self, code: str, lost: ConnectionAuthorityLost | None = None) -> None:
        self.code: str = code
        self.lost: ConnectionAuthorityLost | None = lost
        super().__init__(code)


@dataclass(frozen=True)
class ExportLease:
    token: UUID
    fence: int


@dataclass(frozen=True)
class DeliveryResult:
    state: str
    reason: str = ""


class ExportAcknowledgement(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    delivery_id: str
    status: Literal["applied", "unchanged"]
    applied: StrictBool
    durable: StrictBool


def _retry[Result](operation: Callable[[], Result]) -> Result:
    for attempt in range(3):
        try:
            return operation()
        except OperationalError as error:
            if database.vendor != "sqlite" or "locked" not in str(error).lower():
                raise
            if attempt == 2:
                raise SurveyConflict("survey_busy") from None
    raise AssertionError("unreachable")


def _organization(delivery_id: UUID) -> int | None:
    return (
        SurveyExport.objects.filter(delivery_id=delivery_id)
        .values_list("destination_organization_id", flat=True)
        .first()
    )


def _prepare(
    row: SurveyExport, current: OrgApiConnection, *, adopt: bool = False
) -> SafeHttpRequest:
    if current.organization_id != row.destination_organization_id:
        raise ExportHold("destination_changed")
    try:
        origin = canonical_origin(current.outbound_base_url)
        config = SurveyPushConfig.model_validate(current.survey_push_config)
    except (InvalidOriginError, ValidationError):
        raise ExportHold("invalid_destination") from None
    remote_org = config.remote_organization_id or str(current.organization_id)
    path = config.path.replace("{org_id}", remote_org)
    if (origin, path, remote_org) != (
        row.destination_origin,
        row.destination_path,
        row.remote_organization_id,
    ):
        raise ExportHold("destination_changed")
    if not adopt and current.config_version != row.config_version:
        raise ExportHold("configuration_changed")
    if (
        current.archived_at is not None
        or not current.enabled
        or not current.survey_push_enabled
    ):
        raise ExportHold("direction_disabled")
    try:
        assert_connection_authority(current, direction="survey_push")
    except ConnectionAuthorityLost as lost:
        raise ExportHold("authority_lost", lost) from None
    except PermissionDenied:
        raise ExportHold("authority_lost") from None
    if not survey_export_available():
        raise ExportHold("survey_writeback_unavailable")
    if current.outbound_auth == "api_key_field":
        raise ExportHold("invalid_config")
    credential = None
    if current.outbound_auth != "none":
        try:
            credential = open_credential(
                current.outbound_credential_ciphertext,
                org_id=current.organization_id,
                connection_id=current.pk,
                origin=origin,
            )
        except CredentialError:
            raise ExportHold("credential_invalid") from None
    encoded = json.dumps(
        row.payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    encoding: Literal["canonical", "canonical_ascii"] = "canonical"
    if hashlib.sha256(encoded).hexdigest() != row.payload_hash:
        # Earlier held intents retain their original encoding and hash.
        encoded = json.dumps(
            row.payload, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        if hashlib.sha256(encoded).hexdigest() != row.payload_hash:
            raise ExportHold("payload_hash_mismatch")
        encoding = "canonical_ascii"
    if len(encoded) > BODY_LIMIT:
        raise ExportHold("request_too_large")
    return SafeHttpRequest(
        url=origin + path,
        method="POST",
        body=row.payload,
        auth=current.outbound_auth,
        credential=credential,
        credential_origin=origin if credential else None,
        body_encoding=encoding,
        request_body_limit=BODY_LIMIT,
        idempotency_key=str(row.delivery_id),
    )


def _settle(row: SurveyExport, state: str, reason: str) -> None:
    row.state = state
    row.last_reason = reason
    row.lease_token = None
    row.lease_until = None
    row.save(
        update_fields=["state", "last_reason", "lease_token", "lease_until", "due_at"]
    )


def schedule_new_export(
    *, row: SurveyExport, connection: OrgApiConnection, now: datetime
) -> None:
    try:
        _prepare(row, connection)
    except ExportHold as hold:
        _settle(row, "held", hold.code)
        if hold.lost is not None:
            transaction.on_commit(hold.lost.cleanup)
    else:
        row.due_at = now
        _settle(row, "pending", "")


def claim_export(*, delivery_id: UUID, now: datetime) -> ExportLease | None:
    org_id = _organization(delivery_id)
    if org_id is None:
        return None

    lost: ConnectionAuthorityLost | None = None

    def operation() -> ExportLease | None:
        nonlocal lost
        with transaction.atomic():
            lock_organization(org_id)
            row = SurveyExport.objects.get(delivery_id=delivery_id)
            due = (
                row.state in ("pending", "retry")
                and row.due_at is not None
                and row.due_at <= now
            )
            abandoned = row.state == "in_flight" and (
                row.lease_until is None or row.lease_until <= now
            )
            if not (due or abandoned):
                return None
            try:
                _prepare(row, OrgApiConnection.objects.get(pk=row.connection_id))
            except ExportHold as hold:
                lost = hold.lost
                _settle(row, "held", hold.code)
                return None
            if row.attempts >= 5:
                _settle(row, "paused", "retries_exhausted")
                return None
            if outbound_busy(org_id, now) >= 2:
                return None
            row.lease_token = uuid4()
            row.fence += 1
            row.lease_until = now + timedelta(seconds=60)
            row.attempts += 1
            row.state = "in_flight"
            row.save(
                update_fields=[
                    "lease_token",
                    "fence",
                    "lease_until",
                    "attempts",
                    "state",
                ]
            )
            return ExportLease(row.lease_token, row.fence)

    lease = _retry(operation)
    if lost is not None:
        lost.cleanup()
    return lease


def resume_export(
    *, delivery_id: UUID, actor: CustomUser, expected_config_version: int, now: datetime
) -> None:
    org_id = _organization(delivery_id)
    if org_id is None:
        raise ExportHold("not_found")

    def operation() -> None:
        with transaction.atomic():
            lock_organization(org_id)
            row = SurveyExport.objects.get(delivery_id=delivery_id)
            current = OrgApiConnection.objects.select_related("organization").get(
                pk=row.connection_id
            )
            require_org_admin(actor, current.organization, None)
            if not actor.is_active:
                raise ExportHold("authority_lost")
            if (
                type(expected_config_version) is not int
                or current.config_version != expected_config_version
            ):
                raise ExportHold("configuration_changed")
            if row.state == "applied":
                raise ExportHold("already_applied")
            _prepare(row, current, adopt=True)
            row.config_version = current.config_version
            row.fence += 1
            row.lease_token = None
            row.lease_until = None
            row.attempts = 0
            row.due_at = now
            row.state = "pending"
            row.last_reason = ""
            row.save(
                update_fields=[
                    "config_version",
                    "fence",
                    "lease_token",
                    "lease_until",
                    "attempts",
                    "due_at",
                    "state",
                    "last_reason",
                ]
            )

    try:
        _retry(operation)
    except ExportHold as hold:
        if hold.lost is not None:
            hold.lost.cleanup()
        raise


def _holds(row: SurveyExport, lease: ExportLease, now: datetime) -> bool:
    return (
        row.state == "in_flight"
        and row.lease_token == lease.token
        and row.fence == lease.fence
        and row.lease_until is not None
        and row.lease_until > now
    )


def _preflight(row: SurveyExport, lease: ExportLease, now: datetime) -> SafeHttpRequest:
    def operation() -> SafeHttpRequest:
        with transaction.atomic():
            lock_organization(row.destination_organization_id)
            current = SurveyExport.objects.get(pk=row.pk)
            if not _holds(current, lease, now):
                raise ExportHold("stale_fence")
            return _prepare(
                current, OrgApiConnection.objects.get(pk=current.connection_id)
            )

    return _retry(operation)


def _classify(response: SafeHttpRawResponse, delivery_id: UUID) -> tuple[str, str]:
    if response.status in (408, 429) or 500 <= response.status <= 599:
        return "retry", f"http_{response.status}"
    if response.status in (401, 403):
        return "paused", "auth_failed"
    if not 200 <= response.status < 300:
        return "paused", "schema_rejected"
    try:
        ack = ExportAcknowledgement.model_validate_json(response.body)
    except ValidationError:
        return "paused", "invalid_acknowledgement"
    if ack.delivery_id != str(delivery_id) or not ack.applied or not ack.durable:
        return "paused", "invalid_acknowledgement"
    return "applied", ack.status


def _retry_after(value: str | None, now: datetime) -> timedelta:
    if value is None:
        return timedelta(0)
    try:
        seconds = (
            int(value)
            if value.isdigit()
            else (parsedate_to_datetime(value) - now).total_seconds()
        )
        return timedelta(seconds=max(0, min(seconds, 1800)))
    except (ValueError, TypeError, OverflowError):
        return timedelta(0)


def deliver_export(*, delivery_id: UUID, now: datetime) -> DeliveryResult:
    started = time.monotonic()
    lease = claim_export(delivery_id=delivery_id, now=now)
    row = SurveyExport.objects.filter(delivery_id=delivery_id).first()
    if row is None:
        return DeliveryResult("missing", "not_found")
    if lease is None:
        return DeliveryResult(row.state, row.last_reason)
    response = None
    lost: ConnectionAuthorityLost | None = None
    try:
        request = _preflight(
            row, lease, now + timedelta(seconds=max(0, time.monotonic() - started))
        )
    except ExportHold as hold:
        lost = hold.lost
        state, reason = "held", hold.code
    else:
        try:
            response = request_bytes(
                request, deadline=time.monotonic() + 15, max_bytes=65536
            )
        except SafeHttpError as error:
            retryable = error.code in (
                "deadline_exceeded",
                "network_failed",
                "dns_failed",
            )
            state, reason = ("retry" if retryable else "paused"), error.code
        else:
            state, reason = _classify(response, delivery_id)

    def finalize() -> DeliveryResult:
        nonlocal state, reason, lost
        with transaction.atomic():
            lock_organization(row.destination_organization_id)
            current = SurveyExport.objects.get(pk=row.pk)
            finished = now + timedelta(seconds=max(0, time.monotonic() - started))
            if not _holds(current, lease, finished):
                return DeliveryResult(current.state, "stale_fence")
            try:
                _prepare(
                    current, OrgApiConnection.objects.get(pk=current.connection_id)
                )
            except ExportHold as hold:
                lost = hold.lost or lost
                state, reason = "held", hold.code
            if state == "retry":
                if current.attempts >= 5:
                    state, reason = "paused", "retries_exhausted"
                else:
                    current.due_at = finished + max(
                        retry_delay(current.attempts),
                        _retry_after(
                            response.retry_after if response else None, finished
                        ),
                    )
            _settle(current, state, reason)
            return DeliveryResult(state, reason)

    result = _retry(finalize)
    if lost is not None:
        lost.cleanup()
    return result


def dispatch_exports(*, now: datetime, limit: int) -> int:
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("invalid_limit")
    started = time.monotonic()
    ids = list(
        SurveyExport.objects.filter(
            Q(state__in=["pending", "retry"], due_at__lte=now)
            | Q(state="in_flight", lease_until__lte=now)
        )
        .order_by("due_at", "pk")
        .values_list("delivery_id", flat=True)[:limit]
    )
    for delivery_id in ids:
        current = now + timedelta(seconds=max(0, time.monotonic() - started))
        deliver_export(delivery_id=delivery_id, now=current)
    return len(ids)
