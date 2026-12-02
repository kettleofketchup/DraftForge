from datetime import datetime
from typing import Annotated
from uuid import UUID

from django.core import signing
from django.db.models import Count
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from org.api_connections.dm_recovery import resume_dm_deliveries
from org.api_connections.schemas import ConnectionConfigError
from org.api_connections.types import DeliverableKind, DmTerminalStatus
from org.api_connections.views import (
    _connection,
    _error,
    _invalid,
    _org,
    check_action_budget,
)
from org.models import OrgApiDmDelivery

PAGE_SIZE = 50
STATES = ("pending", "retry", "paused")
CURSOR_SALT = "org-api-connections.dm-deliveries"


class DmResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config_version: Annotated[int, Field(strict=True, gt=0)]
    rebind_origin: StrictBool = False


class DmDeliveryRow(BaseModel):
    delivery_id: UUID
    ledger_id: int
    kind: DeliverableKind
    dm_status: DmTerminalStatus
    org_user_id: int | None
    display_name: str | None
    state: str
    attempts: int
    last_reason: str
    created_at: datetime
    due_at: datetime


def _row(delivery: OrgApiDmDelivery) -> dict[str, object]:
    member = delivery.org_user
    return DmDeliveryRow(
        delivery_id=delivery.delivery_id,
        ledger_id=delivery.dm_id,
        kind=delivery.payload["dm"]["kind"],
        dm_status=delivery.dm_status,
        org_user_id=delivery.org_user_id,
        display_name=(
            member.guild_nickname
            or member.user.discordNickname
            or member.user.nickname
            or member.user.username
        )
        if member is not None
        else None,
        state=delivery.state,
        attempts=delivery.attempts,
        last_reason=delivery.last_reason,
        created_at=delivery.created_at,
        due_at=delivery.due_at,
    ).model_dump(mode="json")


@api_view(["GET"])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def connection_dm_deliveries(
    request: Request, org_id: int, connection_id: int
) -> Response:
    org = _org(request, org_id)
    connection = _connection(org, connection_id)
    params = request.query_params
    if set(params) - {"state", "cursor"}:
        return _invalid()
    state = params.get("state", "")
    if state and state not in STATES:
        return _invalid()
    rows = OrgApiDmDelivery.objects.filter(connection=connection)
    counts = dict(
        rows.values("state").annotate(total=Count("pk")).values_list("state", "total")
    )
    reasons = dict(
        rows.filter(state="paused")
        .exclude(last_reason="")
        .values("last_reason")
        .annotate(total=Count("pk"))
        .values_list("last_reason", "total")
    )
    rows = rows.filter(state=state) if state else rows.filter(state__in=STATES)
    if cursor := params.get("cursor"):
        try:
            position = signing.loads(cursor, salt=CURSOR_SALT)
        except signing.BadSignature:
            return _invalid("invalid_cursor")
        if (
            type(position) is not dict
            or position.get("c") != connection.pk
            or position.get("s") != state
            or type(position.get("p")) is not int
        ):
            return _invalid("invalid_cursor")
        rows = rows.filter(pk__gt=position["p"])
    page = list(
        rows.nocache()
        .select_related("org_user__user__base_profile")
        .order_by("pk")[: PAGE_SIZE + 1]
    )
    more = len(page) > PAGE_SIZE
    page = page[:PAGE_SIZE]
    return Response(
        {
            "counts": {
                name: counts.get(name, 0) for name in OrgApiDmDelivery.State.values
            },
            "paused_reasons": reasons,
            "rows": [_row(delivery) for delivery in page],
            "next_cursor": signing.dumps(
                {"c": connection.pk, "s": state, "p": page[-1].pk},
                salt=CURSOR_SALT,
            )
            if more
            else None,
        }
    )


@api_view(["POST"])
@authentication_classes([SessionAuthentication])
@permission_classes([IsAuthenticated])
def connection_dm_delivery_resume(
    request: Request, org_id: int, connection_id: int
) -> Response:
    org = _org(request, org_id)
    connection = _connection(org, connection_id)
    try:
        body = DmResumeRequest.model_validate(request.data)
    except ValidationError:
        return _invalid()
    check_action_budget(org.pk, request.user.pk, kind="manual")
    try:
        resumed = resume_dm_deliveries(
            connection,
            actor=request.user,
            expected_version=body.config_version,
            rebind_origin=body.rebind_origin,
        )
    except ConnectionConfigError as exc:
        return _error(exc)
    return Response({"resumed": resumed})
