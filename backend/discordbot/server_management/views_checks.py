from typing import Any

from pydantic import ValidationError
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from discordbot.models_server_management import DiscordServerManagement
from discordbot.server_management.checks import (
    DraftError,
    ManagementConflict,
    management_checks,
    require_fresh_guild,
)
from discordbot.server_management.schemas import (
    ManagementChecksRequest,
    ServerManagementError,
    ServerManagementErrorCode,
)
from discordbot.services.permissions import (
    DiscordPermissionRefreshThrottle,
    validation_error_details,
)
from org.models import Organization
from org.permissions import has_org_staff_access
from telemetry.logging import get_logger

log = get_logger(__name__)

CONFLICT_TEXT: dict[str, str] = {
    "unverified_guild": (
        "Grant server management for this org's Discord server before checking it."
    ),
    "stale_config": (
        "The connected server changed. Reset server management to set it up "
        "for the new server."
    ),
}
DRAFT_TEXT: dict[str, str] = {
    "unknown_id": "A role or category is not in this org's Discord server.",
    "invalid_permissions": "Those permissions cannot be managed by DraftForge.",
}


def _error(
    code: ServerManagementErrorCode,
    detail: str,
    status: int,
    *,
    errors: list[dict[str, Any]] | None = None,
) -> Response:
    body = ServerManagementError(code=code, detail=detail, errors=errors)
    return Response(body.model_dump(mode="json"), status=status)


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def server_management_checks(request: Request, pk: int) -> Response:
    org = Organization.objects.nocache().filter(pk=pk).first()
    if org is None:
        return _error("not_found", "That organization does not exist.", 404)
    if not has_org_staff_access(request.user, org):
        return _error("not_permitted", "Permission denied", 403)
    management = DiscordServerManagement.objects.filter(organization=org).first()
    draft = None
    if request.method == "POST":
        try:
            draft = ManagementChecksRequest.model_validate(request.data)
        except ValidationError as exc:
            return _error(
                "invalid_request",
                "Invalid server management check request",
                400,
                errors=validation_error_details(exc),
            )
        refresh = draft.refresh
    else:
        refresh = request.query_params.get("refresh", "").lower() == "true"
    try:
        require_fresh_guild(management, org)
    except ManagementConflict as exc:
        log.info(
            "dsm_checks_conflict",
            system="discord",
            subsystem="server_management",
            org_id=org.pk,
            code=exc.code,
        )
        return _error(exc.code, CONFLICT_TEXT[exc.code], 409)
    throttled = refresh and not DiscordPermissionRefreshThrottle().allow_request(
        request, None
    )
    try:
        result = management_checks(
            management, org, draft, refresh=refresh and not throttled
        )
    except DraftError as exc:
        return _error(exc.code, DRAFT_TEXT[exc.code], 400)
    if throttled:
        for check in result.checks:
            check.refresh_state = "throttled"
    return Response(result.model_dump(mode="json"))
