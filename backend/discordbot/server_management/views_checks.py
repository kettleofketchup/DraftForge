from django.shortcuts import get_object_or_404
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
from discordbot.server_management.schemas import ManagementChecksRequest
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


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def server_management_checks(request: Request, pk: int) -> Response:
    org = get_object_or_404(Organization.objects.nocache(), pk=pk)
    if not has_org_staff_access(request.user, org):
        return Response(
            {"detail": "Permission denied", "code": "not_permitted"}, status=403
        )
    management = DiscordServerManagement.objects.filter(organization=org).first()
    draft = None
    if request.method == "POST":
        try:
            draft = ManagementChecksRequest.model_validate(request.data)
        except ValidationError as exc:
            return Response(
                {
                    "detail": "Invalid server management check request",
                    "code": "invalid_request",
                    "errors": validation_error_details(exc),
                },
                status=400,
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
        return Response(
            {"detail": CONFLICT_TEXT[exc.code], "code": exc.code}, status=409
        )
    throttled = refresh and not DiscordPermissionRefreshThrottle().allow_request(
        request, None
    )
    try:
        result = management_checks(
            management, org, draft, refresh=refresh and not throttled
        )
    except DraftError as exc:
        return Response({"detail": DRAFT_TEXT[exc.code], "code": exc.code}, status=400)
    if throttled:
        for check in result.checks:
            check.refresh_state = "throttled"
    return Response(result.model_dump(mode="json"))
