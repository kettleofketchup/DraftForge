"""Internal API for DiscordMessageLog: create, lease, finalize, search and sweep."""

from datetime import timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone as tz
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.request import Request
from rest_framework.response import Response

from common.internal_api.auth import InternalServiceAuth, IsInternalService
from common.internal_api.validation import validate_required
from discordbot.models import DiscordMessageLog
from events.discord.state import message_log_exists
from telemetry.logging import get_logger

log = get_logger(__name__)

_auth: list[type[InternalServiceAuth]] = [InternalServiceAuth]
_perm: list[type[IsInternalService]] = [IsInternalService]


# ---------------------------------------------------------------------------
# DiscordMessageLog (CACHED — .update() bypasses cacheops; write via save/create)
# ---------------------------------------------------------------------------


@api_view(["POST"])
@authentication_classes(_auth)
@permission_classes(_perm)
def create_discord_message_log(request: Request) -> Response:
    """Create a DiscordMessageLog entry.

    For reminder-type sources, checks idempotency: if a successful log
    with the same source+source_id already exists, returns it instead
    of creating a duplicate.
    """

    ALLOWED_FIELDS = {
        "channel_id",
        "embed_data",
        "source",
        "source_id",
        "discord_message_id",
        "status_code",
        "response_data",
        "success",
        "fired_by_user_id",
        "tournament_log_id",
    }
    IDEMPOTENT_SOURCES = {
        "signup_reminder",
        "attendance_reminder",
        "profile_reminder",
    }
    err = validate_required(
        request.data, ["channel_id", "source", "source_id", "embed_data"]
    )
    if err:
        return err
    data = {k: v for k, v in request.data.items() if k in ALLOWED_FIELDS}

    # Map fired_by_user_id → fired_by_id (Django FK column name)
    if "fired_by_user_id" in data:
        data["fired_by_id"] = data.pop("fired_by_user_id")

    # Idempotency for reminder sources — prevent duplicate posts
    source = data.get("source")
    source_id = data.get("source_id")
    if source in IDEMPOTENT_SOURCES and source_id:
        existing = DiscordMessageLog.objects.filter(
            source=source, source_id=source_id, success=True
        ).first()
        if existing:
            return Response(
                {"id": existing.pk, "deduplicated": True},
                status=status.HTTP_200_OK,
            )

    entry = DiscordMessageLog.objects.create(**data)
    return Response({"id": entry.pk}, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@authentication_classes(_auth)
@permission_classes(_perm)
def claim_discord_message_log(request: Request) -> Response:
    """Acquire a pre-send lease for a (source, source_id) Discord message.

    Worker passes channel_id + embed_data so the row is fully populated at
    INSERT time (DiscordMessageLog requires both as non-null fields). The
    partial unique index on (source, source_id) WHERE success IS NOT FALSE
    raises IntegrityError if a pending or successful row already exists for
    this (source, source_id) — we catch it and return 409 so the worker
    short-circuits before the Discord HTTP send.
    """

    err = validate_required(
        request.data, ["source", "source_id", "channel_id", "embed_data"]
    )
    if err:
        return err

    create_kwargs = {
        "source": request.data["source"],
        "source_id": request.data["source_id"],
        "channel_id": request.data["channel_id"],
        "embed_data": request.data["embed_data"],
        "success": None,
        "claimed_at": tz.now(),
    }
    if "fired_by_user_id" in request.data:
        create_kwargs["fired_by_id"] = request.data["fired_by_user_id"]
    if "tournament_log_id" in request.data:
        create_kwargs["tournament_log_id"] = request.data["tournament_log_id"]

    try:
        with transaction.atomic():
            row = DiscordMessageLog.objects.create(**create_kwargs)
        return Response({"id": row.pk}, status=status.HTTP_201_CREATED)
    except IntegrityError:
        return Response({}, status=status.HTTP_409_CONFLICT)


@api_view(["POST"])
@authentication_classes(_auth)
@permission_classes(_perm)
def finalize_discord_message_log(request: Request, log_id: int) -> Response:
    """Update the lease row to its final state after the Discord HTTP send.

    Returns 200 on update or 410 Gone if the row was already swept by
    sweep_stale_discord_leases (worker took >5 min between claim and finalize).
    """

    err = validate_required(request.data, ["success"])
    if err:
        return err

    update_fields = {"success": bool(request.data["success"])}
    for k in ("discord_message_id", "status_code", "response_data"):
        if k in request.data:
            update_fields[k] = request.data[k]

    with transaction.atomic():
        row = (
            DiscordMessageLog.objects.select_for_update()
            .nocache()
            .filter(pk=log_id)
            .first()
        )
        if row is None:
            return Response(
                {"detail": "log row not found (likely swept)"},
                status=status.HTTP_410_GONE,
            )
        for field, value in update_fields.items():
            setattr(row, field, value)
        row.save(update_fields=list(update_fields))
    return Response({}, status=status.HTTP_200_OK)


@api_view(["GET"])
@authentication_classes(_auth)
@permission_classes(_perm)
def check_message_log_exists(request: Request) -> Response:
    """Check if a non-failed DiscordMessageLog row exists (for celery idempotency).

    Matches the partial unique condition: NULL pending or True succeeded
    rows count as "exists"; False failed rows do not. This is a load-shedder
    in the fire path — the actual idempotency guarantee is the DB constraint
    on the claim endpoint above.
    """

    source = request.query_params.get("source")
    source_id = request.query_params.get("source_id")
    if not source or not source_id:
        return Response(
            {"error": "source and source_id required"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response({"exists": message_log_exists(source, source_id)})


@api_view(["GET"])
@authentication_classes(_auth)
@permission_classes(_perm)
def search_message_logs(request: Request) -> Response:
    """Search DiscordMessageLog entries with filters.

    Query params: source, source_id, success, source__in (comma-separated),
    order_by (default: -created_at), limit (default: 10)
    """

    qs = DiscordMessageLog.objects.all()
    params = request.query_params

    if params.get("source"):
        qs = qs.filter(source=params["source"])
    if params.get("source__in"):
        qs = qs.filter(source__in=params["source__in"].split(","))
    if params.get("source_id"):
        qs = qs.filter(source_id=params["source_id"])
    if params.get("success"):
        qs = qs.filter(success=params["success"].lower() == "true")

    order_by = params.get("order_by", "-created_at")
    if order_by in ("created_at", "-created_at"):
        qs = qs.order_by(order_by)

    limit = min(int(params.get("limit", 10)), 100)
    entries = qs[:limit]

    data = [
        {
            "id": e.pk,
            "channel_id": e.channel_id,
            "source": e.source,
            "source_id": e.source_id,
            "discord_message_id": e.discord_message_id,
            "status_code": e.status_code,
            "success": e.success,
            "response_data": e.response_data,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in entries
    ]
    return Response(data)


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
