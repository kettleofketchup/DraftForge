"""Internal API endpoints for celery workers and Discord bot.

All endpoints require InternalServiceAuth (X-Internal-Token header).
All cached model writes use invalidate_after_commit() for safety — this fires
immediately when called outside a transaction (Django autocommit mode), and
defers until commit when called inside @transaction.atomic.

Field whitelists on update endpoints prevent unintended field modifications.
"""

from datetime import timedelta
from typing import Any

from django.utils import timezone as tz
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.request import Request
from rest_framework.response import Response

from app.auth import InternalServiceAuth, IsInternalService
from discordbot.models import DiscordMessageLog
from telemetry.logging import get_logger

log = get_logger(__name__)

_auth = [InternalServiceAuth]
_perm = [IsInternalService]


# ---------------------------------------------------------------------------
# Discord lease sweeper
# ---------------------------------------------------------------------------


def _parse_nonneg_int(
    value: Any, field_name: str, default: int
) -> tuple[int | None, Response | None]:
    """Parse a non-negative integer threshold field.

    Returns (parsed, error_response). Refuses negatives explicitly —
    a negative threshold would push the cutoff into the future and the
    sweep would match every row in the table.
    """
    if value is None:
        return default, None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None, Response(
            {"error": f"{field_name} must be an integer"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if parsed < 0:
        return None, Response(
            {"error": f"{field_name} must be >= 0"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return parsed, None


@api_view(["POST"])
@authentication_classes(_auth)
@permission_classes(_perm)
def sweep_stale_discord_leases(request: Request) -> Response:
    """Reap stuck DiscordMessageLog rows.

    Body (all optional, must be non-negative):
        pending_threshold_minutes: default 5 — NULL-success rows older
            than this are considered crashed workers, deleted so the
            next poll can re-claim.
        failed_threshold_hours: default 1 — success=False rows older
            than this are considered transiently failed, deleted so the
            next poll can retry. Admins should investigate via the
            original log row before it ages out.

    Returns {pending_swept, failed_swept, total}.
    """

    pending_minutes, err = _parse_nonneg_int(
        request.data.get("pending_threshold_minutes"),
        "pending_threshold_minutes",
        default=5,
    )
    if err is not None:
        return err
    failed_hours, err = _parse_nonneg_int(
        request.data.get("failed_threshold_hours"),
        "failed_threshold_hours",
        default=1,
    )
    if err is not None:
        return err

    now = tz.now()
    pending_threshold = now - timedelta(minutes=pending_minutes)
    failed_threshold = now - timedelta(hours=failed_hours)

    pending_swept, _ = DiscordMessageLog.objects.filter(
        success__isnull=True,
        claimed_at__lt=pending_threshold,
    ).delete()
    failed_swept, _ = DiscordMessageLog.objects.filter(
        success=False,
        claimed_at__lt=failed_threshold,
    ).delete()

    total = pending_swept + failed_swept
    if total:
        log.info(
            "discord_leases_swept",
            system="discord",
            subsystem="lease",
            pending_swept=pending_swept,
            failed_swept=failed_swept,
            total=total,
            pending_threshold_minutes=pending_minutes,
            failed_threshold_hours=failed_hours,
        )
    return Response(
        {
            "pending_swept": pending_swept,
            "failed_swept": failed_swept,
            "total": total,
        }
    )
