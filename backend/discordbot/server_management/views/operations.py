from django.db import transaction
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from app.models import CustomUser
from discordbot.server_management import lifecycle
from discordbot.server_management.hooks import enqueue_management_sync
from discordbot.server_management.schemas import SyncQueued
from discordbot.server_management.views.build import _config_response
from discordbot.server_management.views.common import (
    _LOG,
    State,
    _management,
    _org,
    _require_write,
    _writable,
    handle_api_errors,
)
from discordbot.server_management.views.errors import (
    ApiError,
    DiscordServerSyncThrottle,
)
from telemetry.logging import get_logger

log = get_logger(__name__)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def server_management_sync(request: Request, pk: int) -> Response:
    org = _org(pk)
    row, _ = _writable(request.user, org)
    if row.state not in (State.ENABLED, State.REVOKING):
        raise ApiError(409, "management_disabled")
    throttle = DiscordServerSyncThrottle(org.pk)
    if not throttle.allow_request(request, None):
        raise ApiError(429, "rate_limited", retry_after=throttle.wait())
    enqueue_management_sync(org.pk, "manual")
    log.info("dsm_sync_requested", **_LOG, org_id=org.pk)
    return Response(SyncQueued().model_dump(mode="json"), status=202)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def server_management_reset(request: Request, pk: int) -> Response:
    org = _org(pk)
    _require_write(request.user, org)
    row = _management(org)
    if row is None or not row.guild_id:
        raise ApiError(409, "unverified_guild")
    actor = request.user if isinstance(request.user, CustomUser) else None
    with transaction.atomic():
        revocation_ids = lifecycle.switch_management_guild(
            row, None, reason="reset", actor=actor
        )
    log.info("dsm_reset", **_LOG, org_id=org.pk, revocations=len(revocation_ids))
    return _config_response(org, request.user)
