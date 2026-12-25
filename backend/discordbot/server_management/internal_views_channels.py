from uuid import UUID

from django.utils import timezone
from pydantic import ValidationError
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.request import Request
from rest_framework.response import Response

from common.internal_api.auth import InternalServiceAuth, IsInternalService
from discordbot.server_management import channels_service, jobs
from discordbot.server_management.constants import org_lease_key
from discordbot.server_management.internal_schemas import LeaseResponse
from discordbot.server_management.internal_schemas_channels import (
    ChannelPlan,
    JobUpdate,
    OccupancyReport,
    OccupancyReportResponse,
    OccupancyResponse,
    RecordUpdates,
    WriteFenceRequest,
    WriteFenceResponse,
)
from discordbot.server_management.internal_views import _acquire, _error, _ok, _release
from telemetry.logging import get_logger

log = get_logger(__name__)

_MAX_OCCUPANCY_IDS = 500


@api_view(["GET"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def channel_plan(request: Request) -> Response:
    kind = request.query_params.get("scope", "")
    try:
        pk = int(request.query_params.get("id", ""))
    except ValueError:
        return _error("invalid_request", 400)
    if kind not in ("tournament", "event"):
        return _error("invalid_request", 400)
    scope: channels_service.Scope = (kind, pk)
    job_id = request.query_params.get("job_id")
    category_id = request.query_params.get("category_id") or None
    plan = channels_service.channel_plan(scope, category_id)
    if job_id:
        entry = jobs.get_job(job_id)
        epoch = plan.epoch
        if (
            entry is None
            or epoch is None
            or entry.get("org_id") != epoch.org_id
            or entry.get("management_id") != epoch.management_id
            or entry.get("guild_id") != epoch.guild_id
            or entry.get("generation") != epoch.generation
            or entry.get("scope") != list(scope)
        ):
            return _ok(ChannelPlan(available=False))
    return _ok(plan)


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def channel_record(request: Request) -> Response:
    try:
        body = RecordUpdates.model_validate(request.data)
    except ValidationError:
        return _error("invalid_request", 400)
    return _ok(channels_service.record_update(body.updates))


@api_view(["GET"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def due_cleanup(request: Request) -> Response:
    return _ok(channels_service.due_cleanup(timezone.now()))


@api_view(["DELETE"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def release_cleanup(request: Request, lease_id: str) -> Response:
    channels_service.release_cleanup(lease_id)
    return Response(status=204)


@api_view(["GET", "POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def occupancy(request: Request) -> Response:
    if request.method == "POST":
        try:
            body = OccupancyReport.model_validate(request.data)
        except ValidationError:
            return _error("invalid_request", 400)
        stored = channels_service.store_occupancy(body, timezone.now())
        log.debug(
            "dsm_occupancy_stored",
            system="discord",
            subsystem="server_management",
            guild_id=body.guild_id,
            channels=len(body.channels),
            stored=stored,
        )
        return _ok(OccupancyReportResponse(stored=stored))
    raw = request.query_params.get("channel_ids", "")
    ids = [c for c in raw.split(",") if c][:_MAX_OCCUPANCY_IDS]
    if not all(c.isdigit() for c in ids):
        return _error("invalid_request", 400)
    return _ok(OccupancyResponse(channels=channels_service.read_occupancy(ids)))


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def job_update(request: Request, job_id: UUID) -> Response:
    try:
        body = JobUpdate.model_validate(request.data)
    except ValidationError:
        return _error("invalid_request", 400)
    if not jobs.update_job(str(job_id), body):
        return _error("unknown_job", 404)
    return Response(status=204)


@api_view(["POST", "DELETE"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def scope_lease(
    request: Request, kind: str, pk: int, lease_id: str | None = None
) -> Response:
    if kind not in ("tournament", "event"):
        return _error("invalid_request", 400)
    if request.method == "DELETE":
        org_id = channels_service.scope_lease_org_id((kind, pk))
        if org_id is not None and lease_id is not None:
            _release(org_lease_key(org_id), lease_id)
        return Response(status=204)
    row = channels_service.scope_management((kind, pk))
    if row is None:
        return _error("plan_unavailable", 409)
    key = org_lease_key(row.organization_id)
    acquired = _acquire(key)
    return _ok(
        LeaseResponse(
            acquired=acquired is not None,
            lease_id=acquired,
            generation=row.sync_generation,
        ),
        status=200 if acquired else 409,
    )


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def write_fence(request: Request) -> Response:
    try:
        body = WriteFenceRequest.model_validate(request.data)
    except ValidationError:
        return _error("invalid_request", 400)
    allowed = channels_service.write_allowed(
        body.epoch, body.lease_id, body.category_ids
    )
    return _ok(WriteFenceResponse(allowed=allowed))
