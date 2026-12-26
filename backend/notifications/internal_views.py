"""Internal notifications API, mounted under ``api/internal/notifications/`` (X-Internal-Token).

Celery workers and the gateway bot have no database: they plan member
messages and record their outcomes here.
"""

from django.contrib.auth import get_user_model
from pydantic import ValidationError
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.request import Request
from rest_framework.response import Response

from common.internal_api.auth import InternalServiceAuth, IsInternalService
from events.models import Event
from notifications.policy import DeliveryResult, plan_deliveries, record_results
from notifications.schemas import (
    PlanBody,
    PlanItem,
    PlanResponse,
    RecordBody,
    RecordResponse,
)
from telemetry.logging import get_logger

log = get_logger(__name__)

_LOG = {"system": "notifications", "subsystem": "internal_api"}


def _invalid() -> Response:
    return Response({"error": "invalid_request"}, status=status.HTTP_400_BAD_REQUEST)


def _user_ids(body: PlanBody) -> list[int | None]:
    discord_ids = {
        r.discord_id for r in body.recipients if r.user_id is None and r.discord_id
    }
    by_discord: dict[str, int] = (
        dict(
            get_user_model()
            .objects.nocache()
            .filter(discordId__in=discord_ids)
            .values_list("discordId", "pk")
        )
        if discord_ids
        else {}
    )
    return [
        r.user_id if r.user_id is not None else by_discord.get(r.discord_id or "")
        for r in body.recipients
    ]


def _event_scope(body: PlanBody) -> tuple[int | None, int | None]:
    """(organization_id, event_id): the event's org when the caller sent none.

    The gateway bot knows only the event. An event that no longer exists is
    dropped, so the delivery row is still written.
    """
    if body.event_id is None:
        return body.organization_id, None
    row = (
        Event.objects.nocache()
        .filter(pk=body.event_id)
        .values_list("organization_id", flat=True)
    )
    found = list(row[:1])
    if not found:
        return body.organization_id, None
    org = body.organization_id if body.organization_id is not None else found[0]
    return org, body.event_id


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def plan(request: Request) -> Response:
    try:
        body = PlanBody.model_validate(request.data)
    except ValidationError:
        return _invalid()
    user_ids = _user_ids(body)
    organization_id, event_id = _event_scope(body)
    try:
        result = plan_deliveries(
            body.message_key,
            [pk for pk in user_ids if pk is not None],
            organization_id=organization_id,
            event_id=event_id,
            tournament_id=body.tournament_id,
            channel=body.channel,
            dedupe_scope=body.dedupe_scope,
        )
    except ValueError:
        log.warning("notification_plan_rejected", **_LOG, message_key=body.message_key)
        return _invalid()
    planned = {item.user_id: item for item in result.items}
    items: list[PlanItem] = []
    for index, (ref, pk) in enumerate(zip(body.recipients, user_ids, strict=True)):
        item = planned.get(pk) if pk is not None else None
        if item is None:
            items.append(
                PlanItem(
                    index=index,
                    user_id=pk,
                    outcome="unknown_recipient",
                    discord_user_id=ref.discord_id or "",
                )
            )
            continue
        items.append(
            PlanItem(
                index=index,
                user_id=item.user_id,
                outcome=item.outcome.value,
                delivery_id=item.delivery_id,
                discord_user_id=item.discord_user_id,
                existing_status=item.existing_status,
                decision=item.decision.value if item.decision else None,
            )
        )
    return Response(
        PlanResponse(
            message_key=result.message_key,
            items=items,
            essential=result.essential,
            dm_fallback_ephemeral=result.dm_fallback_ephemeral,
        ).model_dump(mode="json")
    )


@api_view(["PATCH"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def deliveries(request: Request) -> Response:
    try:
        body = RecordBody.model_validate(request.data)
    except ValidationError:
        return _invalid()
    summary = record_results(
        DeliveryResult(
            delivery_id=r.delivery_id,
            status=r.status.value,
            error_code=r.error_code,
            http_status=r.http_status,
            dm_id=r.dm_id,
        )
        for r in body.results
    )
    return Response(
        RecordResponse(updated=summary.updated, ignored=summary.ignored).model_dump()
    )
