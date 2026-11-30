import time
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from django.db import transaction
from django.utils import timezone
from pydantic import JsonValue
from rest_framework.exceptions import PermissionDenied

from common.safe_http.client import SafeHttpError, request_json
from common.safe_http.origin import InvalidOriginError, canonical_origin
from common.safe_http.types import SafeHttpRequest, SafeHttpResponse
from org.api_connections.authority import (
    ConnectionAuthorityLost,
    assert_connection_authority,
    denial_code,
)
from org.api_connections.crypto import CredentialError, open_credential
from org.api_connections.limits import OUTBOUND_REQUESTS_PER_ORG, REQUEST_SECONDS
from org.api_connections.pull import connection_config
from org.api_connections.push import retry_delay
from org.api_connections.runs import lock_organization, outbound_busy
from org.api_connections.schemas import ConnectionConfigError
from org.api_connections.types import ConnectionConfig, StepResult, WorkClaim
from org.models import OrgApiConnection, OrgApiDmDelivery, OrgUser
from telemetry.logging import get_logger

log = get_logger(__name__)
State = OrgApiDmDelivery.State
MAX_ATTEMPTS = 5
LEASE_SECONDS = 60
ACK_BYTES = 64 * 1024
RETRYABLE_TRANSPORT = frozenset({"deadline_exceeded", "network_failed", "dns_failed"})


class _Hold(Exception):
    def __init__(
        self, state: str, reason: str, lost: ConnectionAuthorityLost | None = None
    ) -> None:
        super().__init__(reason)
        self.state: str = state
        self.reason: str = reason
        self.lost: ConnectionAuthorityLost | None = lost


def _settle(delivery: OrgApiDmDelivery, state: str, reason: str) -> None:
    delivery.state = state
    delivery.last_reason = reason
    delivery.lease_token = None
    delivery.lease_expires_at = None
    delivery.save(
        update_fields=[
            "state",
            "last_reason",
            "lease_token",
            "lease_expires_at",
            "due_at",
            "updated_at",
        ]
    )


def acquire_dm_delivery_lease(
    delivery_id: UUID, *, now: datetime | None = None
) -> UUID | None:
    now = now or timezone.now()
    organization_id = (
        OrgApiDmDelivery.objects.filter(delivery_id=delivery_id)
        .values_list("connection__organization_id", flat=True)
        .first()
    )
    if organization_id is None:
        return None
    with transaction.atomic():
        lock_organization(organization_id)
        delivery = (
            OrgApiDmDelivery.objects.select_for_update()
            .filter(delivery_id=delivery_id)
            .first()
        )
        if delivery is None:
            return None
        due = delivery.state in (State.PENDING, State.RETRY) and delivery.due_at <= now
        abandoned = delivery.state == State.IN_FLIGHT and (
            delivery.lease_expires_at is None or delivery.lease_expires_at <= now
        )
        if not (due or abandoned):
            return None
        if delivery.org_user_id is None:
            _settle(delivery, State.CANCELED, "membership_removed")
            return None
        if delivery.attempts >= MAX_ATTEMPTS:
            _settle(delivery, State.PAUSED, "attempts_exhausted")
            return None
        if (
            outbound_busy(organization_id, now, exclude_dm_delivery=delivery.pk)
            >= OUTBOUND_REQUESTS_PER_ORG
        ):
            return None
        fence = uuid4()
        delivery.state = State.IN_FLIGHT
        delivery.lease_token = fence
        delivery.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
        delivery.attempts += 1
        delivery.save(
            update_fields=[
                "state",
                "lease_token",
                "lease_expires_at",
                "attempts",
                "updated_at",
            ]
        )
    return fence


def _lock_fenced(delivery_id: UUID, fence: UUID) -> OrgApiDmDelivery | None:
    return (
        OrgApiDmDelivery.objects.select_for_update()
        .filter(
            delivery_id=delivery_id,
            state=State.IN_FLIGHT,
            lease_token=fence,
            lease_expires_at__gt=timezone.now(),
        )
        .first()
    )


def _check(
    delivery: OrgApiDmDelivery, connection: OrgApiConnection
) -> ConnectionConfig:
    if connection.archived_at is not None:
        raise _Hold(State.CANCELED, "connection_archived")
    if (
        delivery.org_user_id is None
        or not OrgUser.objects.nocache()
        .filter(pk=delivery.org_user_id, organization_id=connection.organization_id)
        .exists()
    ):
        raise _Hold(State.CANCELED, "membership_removed")
    try:
        origin = canonical_origin(connection.outbound_base_url)
    except InvalidOriginError:
        origin = ""
    if origin != delivery.destination_origin:
        raise _Hold(State.PAUSED, "origin_changed")
    if connection.config_version != delivery.config_version:
        raise _Hold(State.PAUSED, "configuration_changed")
    if not (connection.enabled and connection.dm_delivery_enabled):
        raise _Hold(State.PAUSED, "direction_disabled")
    try:
        assert_connection_authority(connection, direction="dm_delivery")
    except ConnectionAuthorityLost as lost:
        raise _Hold(State.PAUSED, "authority_lost", lost) from None
    except PermissionDenied as denied:
        raise _Hold(State.PAUSED, denial_code(denied)) from None
    try:
        return connection_config(connection)
    except ConnectionConfigError:
        raise _Hold(State.PAUSED, "invalid_config") from None


def _prepare(
    delivery: OrgApiDmDelivery, connection: OrgApiConnection
) -> SafeHttpRequest:
    config = _check(delivery, connection)
    dm = config.dm_delivery_config
    field = dm.credential_field if config.outbound_auth == "api_key_field" else None
    credential = None
    if config.outbound_auth != "none":
        try:
            credential = open_credential(
                connection.outbound_credential_ciphertext,
                org_id=connection.organization_id,
                connection_id=connection.pk,
                origin=delivery.destination_origin,
            )
        except CredentialError as exc:
            raise _Hold(State.PAUSED, exc.code) from None
    query: dict[str, JsonValue] = {}
    for key, value in dm.query.items():
        if field is not None and key == field.key:
            continue
        if value == "{{org.id}}":
            query[key] = connection.organization_id
        elif isinstance(value, str) and ("{{" in value or "}}" in value):
            raise _Hold(State.PAUSED, "invalid_config")
        else:
            query[key] = value
    return SafeHttpRequest(
        url=connection.outbound_base_url.rstrip("/")
        + dm.path.replace("{org_id}", str(connection.organization_id)),
        method="POST",
        query=query,
        body=dict(delivery.payload),
        auth=config.outbound_auth,
        credential=credential,
        credential_origin=(
            delivery.destination_origin if credential is not None else None
        ),
        credential_field=field,
        idempotency_key=str(delivery.delivery_id),
    )


def _classify(
    delivery: OrgApiDmDelivery, response: SafeHttpResponse
) -> tuple[str, str]:
    status = response.status
    if status in (401, 403):
        return State.PAUSED, "auth_failed"
    if status in (408, 429) or status >= 500:
        return State.RETRY, f"http_{status}"
    if not 200 <= status < 300:
        return State.PAUSED, "schema_rejected"
    data = response.data
    if (
        isinstance(data, dict)
        and data.get("delivery_id") == str(delivery.delivery_id)
        and data.get("status") in ("applied", "unchanged")
    ):
        return State.APPLIED, str(data["status"])
    return State.PAUSED, "invalid_acknowledgement"


def _finish(delivery: OrgApiDmDelivery, state: str, reason: str) -> StepResult:
    if state == State.RETRY:
        if delivery.attempts >= MAX_ATTEMPTS:
            state, reason = State.PAUSED, "attempts_exhausted"
        else:
            delivery.due_at = timezone.now() + retry_delay(delivery.attempts)
    _settle(delivery, state, reason)
    log.info(
        "api_connection_dm_delivery",
        system="org",
        subsystem="api_connections",
        connection_id=delivery.connection_id,
        delivery_id=str(delivery.delivery_id),
        ledger_id=delivery.dm_id,
        state=state,
        reason=reason,
        attempts=delivery.attempts,
    )
    return StepResult(state, False, None if state == State.APPLIED else reason)


def _step_dm_delivery(delivery_id: UUID, *, fence: UUID) -> StepResult:
    delivery = OrgApiDmDelivery.objects.filter(delivery_id=delivery_id).first()
    if delivery is None:
        return StepResult("missing", False, "not_found")
    organization_id = OrgApiConnection.objects.values_list(
        "organization_id", flat=True
    ).get(pk=delivery.connection_id)
    hold: _Hold | None = None
    with transaction.atomic():
        lock_organization(organization_id)
        locked = _lock_fenced(delivery_id, fence)
        if locked is None:
            delivery.refresh_from_db()
            return StepResult(delivery.state, False, "stale_fence")
        connection = OrgApiConnection.objects.get(pk=locked.connection_id)
        try:
            request = _prepare(locked, connection)
        except _Hold as error:
            hold = error
            result = _finish(locked, hold.state, hold.reason)
    if hold is not None:
        if hold.lost is not None:
            hold.lost.cleanup()
        return result
    try:
        response = request_json(
            request, deadline=time.monotonic() + REQUEST_SECONDS, max_bytes=ACK_BYTES
        )
    except SafeHttpError as exc:
        if exc.code in RETRYABLE_TRANSPORT:
            state, reason = State.RETRY, exc.code
        elif exc.code == "invalid_json":
            state, reason = State.PAUSED, "invalid_acknowledgement"
        else:
            state, reason = State.PAUSED, exc.code
    else:
        state, reason = _classify(delivery, response)
    del request
    with transaction.atomic():
        lock_organization(organization_id)
        locked = _lock_fenced(delivery_id, fence)
        if locked is None:
            delivery.refresh_from_db()
            return StepResult(delivery.state, False, "stale_fence")
        connection = OrgApiConnection.objects.get(pk=locked.connection_id)
        try:
            _check(locked, connection)
        except _Hold as error:
            hold = error
            state, reason = hold.state, hold.reason
        result = _finish(locked, state, reason)
    if hold is not None and hold.lost is not None:
        hold.lost.cleanup()
    return result


def step_dm_delivery(
    delivery_id: UUID, *, fence: UUID, refill_remaining: int = 0
) -> StepResult:
    result = _step_dm_delivery(delivery_id, fence=fence)
    if (
        refill_remaining <= 0
        or result.continuation
        or result.error_code in ("stale_fence", "not_found")
    ):
        return result
    organization_id = (
        OrgApiDmDelivery.objects.filter(delivery_id=delivery_id)
        .values_list("connection__organization_id", flat=True)
        .first()
    )
    if organization_id is None:
        return result
    now = timezone.now()
    candidates = list(
        OrgApiDmDelivery.objects.filter(
            connection__organization_id=organization_id,
            state__in=(State.PENDING, State.RETRY),
            due_at__lte=now,
        )
        .order_by("due_at", "pk")
        .values_list("delivery_id", flat=True)[:200]
    )
    for candidate in candidates:
        following = acquire_dm_delivery_lease(candidate, now=now)
        if following is not None:
            return replace(
                result,
                next_claim=WorkClaim(candidate, following, kind="dm_delivery"),
            )
    return result
