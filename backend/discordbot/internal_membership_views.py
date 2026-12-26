from typing import Any
from uuid import UUID

from django.core.exceptions import ObjectDoesNotExist, RequestDataTooBig
from django.utils import timezone
from pydantic import BaseModel, ValidationError
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.request import Request
from rest_framework.response import Response

from common.internal_api.auth import InternalServiceAuth, IsInternalService
from discordbot import membership_schemas as schemas
from discordbot.membership_fetch import AccessProof
from discordbot.membership_limits import MAX_BODY_BYTES
from org.discord_sync import checks, runs, sources
from org.discord_sync.fence import FenceBusy, membership_fence
from org.models import OrgDiscordMembershipRun, OrgDiscordMembershipSync

REQUEST_MODELS: dict[str, type[BaseModel]] = {
    "sources/claim": schemas.SourceClaimRequest,
    "sources/heartbeat": schemas.SourceHeartbeatRequest,
    "hints": schemas.HintRequest,
    "runs/claim-due": schemas.ClaimRunsRequest,
    "pages": schemas.StagePageRequest,
    "finalize": schemas.FinalizeRequest,
    "advance": schemas.RunLeaseRequest,
    "renew": schemas.RunLeaseRequest,
    "release": schemas.RunLeaseRequest,
    "finish": schemas.RunLeaseRequest,
    "fail": schemas.FailRunRequest,
    "checks/claim": schemas.ClaimChecksRequest,
    "checks/results": schemas.CheckResultsRequest,
    "sweep": schemas.EmptyRequest,
}


def reply(model: type[BaseModel], value: Any) -> Response:
    return Response(model.model_validate(value).model_dump(mode="json"))


def conflict(code: str = "stale_lease") -> Response:
    return Response({"code": code}, status=409)


def oversized(request: Request) -> bool:
    try:
        return (
            int(request.META.get("CONTENT_LENGTH") or 0) > MAX_BODY_BYTES
            or len(request.body) > MAX_BODY_BYTES
        )
    except RequestDataTooBig:
        return True


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def membership_endpoint(
    request: Request, operation: str, run_id: UUID | None = None
) -> Response:
    if oversized(request):
        return Response({"code": "body_too_large"}, status=413)
    try:
        body = REQUEST_MODELS[operation].model_validate(request.data)
    except ValidationError:
        return Response({"code": "invalid_request"}, status=400)
    try:
        return execute(operation, body, run_id)
    except ObjectDoesNotExist:
        return Response({"code": "run_not_found"}, status=404)
    except FenceBusy:
        return Response({"code": "fence_busy"}, status=409)


def execute(operation: str, body: Any, run_id: UUID | None) -> Response:
    now = timezone.now()
    match operation:
        case "sources/claim":
            result = sources.claim(
                body.guild_id,
                producer_label=body.producer_id,
                current_owner_token=body.current_owner_token,
            )
            if isinstance(result, sources.SourceConflict):
                return conflict(result.code)
            return reply(schemas.SourceClaimResponse, result)
        case "sources/heartbeat":
            accepted = sources.heartbeat(**body.model_dump())
            return (
                reply(schemas.AcceptedResponse, {"accepted": True})
                if accepted
                else conflict("source_stale")
            )
        case "hints":
            result = sources.record_hint(**body.model_dump(exclude={"kind"}))
            return reply(schemas.HintResponse, result)
        case "runs/claim-due":
            return reply(
                schemas.ClaimRunsResponse,
                {"runs": runs.claim_due(now=now, **body.model_dump())},
            )
        case "checks/claim":
            if body.scope == "pending":
                handles = checks.claim(
                    scope="pending", run_id=None, limit=body.limit, now=now
                )
            else:
                row = OrgDiscordMembershipRun.objects.nocache().get(pk=body.run_id)
                with membership_fence(
                    row.organization_id, guild_id=row.guild_id
                ) as sync:
                    row = OrgDiscordMembershipRun.objects.nocache().get(pk=body.run_id)
                    if not runs._lease_matches(
                        row, body.lease_token, now
                    ) or not runs._valid_run(sync, row, now):
                        return conflict()
                    handles = checks.claim(
                        scope="run", run_id=row.pk, limit=body.limit, now=now
                    )
            return reply(schemas.ClaimChecksResponse, {"checks": handles})
        case "checks/results":
            proof = (
                AccessProof(**body.access_proof.model_dump())
                if body.access_proof
                else None
            )
            results = [
                checks.CheckResult(
                    **item.model_dump(exclude={"member"}),
                    member=item.member,
                    access_proof=proof,
                )
                for item in body.results
            ]
            return reply(schemas.ApplyCounts, checks.apply_results(results, now=now))
        case "sweep":
            return reply(schemas.SweepResponse, runs.sweep(now))
    if run_id is None:
        raise ValueError("Run route requires a run id")
    match operation:
        case "pages":
            result = runs.stage_page(
                run_id,
                lease_token=body.lease_token,
                page_index=body.page_index,
                members=body.members,
            )
            return reply(schemas.StagePageResponse, {"status": result})
        case "finalize":
            return reply(
                schemas.FinalizeResponse,
                {"status": runs.finalize(run_id, **body.model_dump())},
            )
        case "advance":
            return reply(
                schemas.RunProgress,
                runs.advance(run_id, lease_token=body.lease_token),
            )
        case "renew":
            expires = runs.renew(run_id, lease_token=body.lease_token, now=now)
            return (
                reply(schemas.RenewResponse, {"lease_expires_at": expires})
                if expires
                else conflict()
            )
        case "release":
            return (
                reply(schemas.AcceptedResponse, {"accepted": True})
                if runs.release(run_id, lease_token=body.lease_token)
                else conflict()
            )
        case "finish" | "fail":
            row = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
            with membership_fence(row.organization_id, guild_id=row.guild_id) as sync:
                row = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
                if not runs._lease_matches(
                    row, body.lease_token, now
                ) or not runs._valid_run(sync, row, now):
                    return conflict()
                if operation == "finish":
                    runs.finish(run_id, lease_token=body.lease_token)
                else:
                    runs.fail(
                        run_id,
                        lease_token=body.lease_token,
                        error_code=body.error_code,
                    )
                row.refresh_from_db()
                if row.state != ("completed" if operation == "finish" else "failed"):
                    return conflict("run_not_finished")
            return reply(schemas.AcceptedResponse, {"accepted": True})
    raise ValueError("Unknown membership operation")


@api_view(["GET"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def targets(request: Request) -> Response:
    if oversized(request):
        return Response({"code": "body_too_large"}, status=413)
    try:
        query = schemas.TargetsRequest.model_validate(request.query_params.dict())
    except ValidationError:
        return Response({"code": "invalid_request"}, status=400)
    rows = list(
        OrgDiscordMembershipSync.objects.nocache()
        .filter(enabled=True, organization_id__gt=query.cursor)
        .order_by("organization_id")
        .values("organization_id", "guild_id", "generation")[:101]
    )
    targets = [
        {
            "org_id": row["organization_id"],
            "guild_id": row["guild_id"],
            "generation": row["generation"],
        }
        for row in rows[:100]
    ]
    return reply(
        schemas.TargetsResponse,
        {
            "targets": targets,
            "next_cursor": targets[-1]["org_id"] if len(rows) > 100 else None,
        },
    )
