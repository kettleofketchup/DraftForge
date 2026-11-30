from uuid import UUID, uuid4

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from pydantic import BaseModel, ValidationError
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.request import Request
from rest_framework.response import Response

from app.auth import InternalServiceAuth, IsInternalService
from discordbot.models_server_management import (
    DiscordManagedCategory,
    DiscordRoleRevocation,
    DiscordServerManagement,
)
from discordbot.permissions.reader import invalidate_guild_snapshots
from discordbot.server_management import channels_service, jobs, plan
from discordbot.server_management.constants import (
    LEASE_TTL_S,
    org_lease_key,
    pending_key,
)
from discordbot.server_management.internal_schemas import (
    GenerationResponse,
    JobUpdate,
    LeaseResponse,
    OccupancyReport,
    OccupancyReportResponse,
    OccupancyResponse,
    RecordUpdates,
    RevocationResult,
    RevocationResultResponse,
    SyncResult,
    SyncResultResponse,
)
from discordbot.services.channels import invalidate_guild_channels
from discordbot.services.roles import invalidate_guild_roles
from org.models import Organization, OrgLog
from telemetry.logging import get_logger

log = get_logger(__name__)

State = DiscordServerManagement.State
SyncState = DiscordServerManagement.SyncState


def revocation_lease_key(revocation: DiscordRoleRevocation) -> str:
    if (
        revocation.org_id is not None
        and Organization.objects.nocache().filter(pk=revocation.org_id).exists()
    ):
        return org_lease_key(revocation.org_id)
    return f"dsm_lease:rev:{revocation.guild_id}:{revocation.role_id}"


def _ok(model: BaseModel, status: int = 200) -> Response:
    return Response(model.model_dump(mode="json"), status=status)


def _error(code: str, status: int) -> Response:
    return Response({"detail": code, "code": code}, status=status)


def _acquire(key: str) -> str | None:
    lease_id = uuid4().hex
    return lease_id if cache.add(key, lease_id, LEASE_TTL_S) else None


def _release(key: str, lease_id: str) -> None:
    if cache.get(key) == lease_id:
        cache.delete(key)


def _invalidate_guild(guild_id: str) -> None:
    invalidate_guild_roles(guild_id)
    invalidate_guild_channels(guild_id)
    invalidate_guild_snapshots(guild_id)


@api_view(["GET"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def orgs(request: Request) -> Response:
    return _ok(plan.syncable_org_list())


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def acquire_lease(request: Request, org_id: int) -> Response:
    row = plan.management_for(org_id)
    if row is None:
        return _error("not_found", 404)
    lease_id = _acquire(org_lease_key(org_id))
    if lease_id is None:
        return _ok(
            LeaseResponse(acquired=False, generation=row.sync_generation), status=409
        )
    DiscordServerManagement.objects.filter(pk=row.pk).update(
        sync_state=SyncState.RUNNING, last_sync_started_at=timezone.now()
    )
    return _ok(
        LeaseResponse(acquired=True, lease_id=lease_id, generation=row.sync_generation)
    )


@api_view(["DELETE"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def release_lease(request: Request, org_id: int, lease_id: str) -> Response:
    _release(org_lease_key(org_id), lease_id)
    return Response(status=204)


@api_view(["GET"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def generation(request: Request, org_id: int) -> Response:
    row = plan.management_for(org_id)
    if row is None:
        return _error("not_found", 404)
    return _ok(GenerationResponse(generation=row.sync_generation, state=row.state))


@api_view(["GET"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def sync_plan(request: Request, org_id: int) -> Response:
    return _ok(plan.build_sync_plan(org_id))


@api_view(["DELETE"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def clear_pending(request: Request, org_id: int) -> Response:
    cache.delete(pending_key(org_id))
    return Response(status=204)


def _apply_categories(row: DiscordServerManagement, body: SyncResult) -> None:
    by_channel = {
        c.channel_id: c
        for c in row.categories.filter(
            channel_id__in=[r.channel_id for r in body.categories]
        )
    }
    now = timezone.now()
    for result in body.categories:
        category = by_channel.get(result.channel_id)
        if category is None:
            continue
        if result.state == "missing":
            if category.state == DiscordManagedCategory.State.ACTIVE:
                category.state = DiscordManagedCategory.State.MISSING
                category.save(update_fields=["state"])
        elif result.state == "removed":
            if category.state == DiscordManagedCategory.State.REMOVING:
                category.delete()
        else:
            category.last_applied_at = now
            category.last_apply_error = result.error or {}
            category.save(update_fields=["last_applied_at", "last_apply_error"])


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def sync_result(request: Request, org_id: int) -> Response:
    try:
        body = SyncResult.model_validate(request.data)
    except ValidationError:
        return _error("invalid_request", 400)
    if cache.get(org_lease_key(org_id)) != body.lease_id:
        return _error("stale_lease", 409)
    with transaction.atomic():
        row = (
            DiscordServerManagement.objects.select_for_update()
            .filter(organization_id=org_id)
            .first()
        )
        if row is None:
            return _error("not_found", 404)
        prior = (row.last_sync_summary or {}).get("state")
        current = body.generation == row.sync_generation
        requeue = body.generation < row.sync_generation
        row.last_sync_summary = {
            **body.summary,
            "state": body.state,
            "generation": body.generation,
            "holders_remaining": (
                body.holders_remaining.model_dump()
                if body.holders_remaining is not None
                else None
            ),
        }
        row.last_sync_started_at = body.started_at
        row.last_sync_finished_at = body.finished_at
        if row.admin_role_id:
            row.admin_role_missing = body.role_missing.admin
        if row.staff_role_id:
            row.staff_role_missing = body.role_missing.staff
        _apply_categories(row, body)
        holders = body.holders_remaining
        if (
            row.state == State.REVOKING
            and current
            and holders is not None
            and holders.admin == 0
            and holders.staff == 0
        ):
            row.state = State.DISABLED
        pending = cache.get(pending_key(org_id)) is not None
        row.sync_state = SyncState.QUEUED if pending or requeue else body.state
        row.save()
        if prior == SyncState.OK and body.state == SyncState.FAILED:
            OrgLog.objects.create(
                organization_id=org_id,
                action="discord_sync_failed",
                details={
                    "reason": body.summary.get("reason"),
                    "errors": len(body.summary.get("errors") or []),
                },
            )
        guild_id = row.guild_id
        if guild_id:
            transaction.on_commit(lambda: _invalidate_guild(guild_id))
    log.info(
        "dsm_sync_result_stored",
        system="discord",
        subsystem="server_management",
        org_id=org_id,
        outcome=body.state,
        generation=body.generation,
        requeue=requeue,
        state=row.state,
    )
    return _ok(SyncResultResponse(accepted=True, requeue=requeue, state=row.state))


@api_view(["GET"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def revocation_plan(request: Request, revocation_id: int) -> Response:
    return _ok(plan.build_revocation_plan(revocation_id))


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def acquire_revocation_lease(request: Request, revocation_id: int) -> Response:
    revocation = DiscordRoleRevocation.objects.filter(pk=revocation_id).first()
    if revocation is None:
        return _error("not_found", 404)
    lease_id = _acquire(revocation_lease_key(revocation))
    if lease_id is None:
        return _ok(LeaseResponse(acquired=False), status=409)
    return _ok(LeaseResponse(acquired=True, lease_id=lease_id))


@api_view(["DELETE"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def release_revocation_lease(
    request: Request, revocation_id: int, lease_id: str
) -> Response:
    revocation = DiscordRoleRevocation.objects.filter(pk=revocation_id).first()
    if revocation is not None:
        _release(revocation_lease_key(revocation), lease_id)
    return Response(status=204)


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def revocation_result(request: Request, revocation_id: int) -> Response:
    try:
        body = RevocationResult.model_validate(request.data)
    except ValidationError:
        return _error("invalid_request", 400)
    if body.state == DiscordRoleRevocation.State.DONE and body.holders_remaining != 0:
        return _error("holders_remaining", 400)
    with transaction.atomic():
        revocation = (
            DiscordRoleRevocation.objects.select_for_update()
            .filter(pk=revocation_id)
            .first()
        )
        if revocation is None:
            return _error("not_found", 404)
        if cache.get(revocation_lease_key(revocation)) != body.lease_id:
            return _error("stale_lease", 409)
        if revocation.state == DiscordRoleRevocation.State.DONE:
            return _ok(
                RevocationResultResponse(accepted=False, state=revocation.state),
                status=409,
            )
        revocation.state = body.state
        revocation.attempts += 1
        revocation.last_error = body.error or {}
        if body.state == DiscordRoleRevocation.State.DONE:
            revocation.finished_at = timezone.now()
        revocation.save()
        guild_id = revocation.guild_id
        transaction.on_commit(lambda: _invalidate_guild(guild_id))
    log.info(
        "dsm_revocation_result_stored",
        system="discord",
        subsystem="server_management",
        revocation_id=revocation_id,
        org_id=revocation.org_id,
        state=body.state,
        attempts=revocation.attempts,
    )
    return _ok(RevocationResultResponse(accepted=True, state=revocation.state))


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
    category_id = request.query_params.get("category_id") or None
    return _ok(channels_service.channel_plan((kind, pk), category_id))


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
