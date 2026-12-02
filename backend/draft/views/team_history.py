"""Recorded-scope draft history: run navigation, checkpoint pages and detail."""

import re
from collections.abc import Callable
from typing import Any
from uuid import UUID

from django.db.models import Max
from django.http import Http404
from django.utils.cache import add_never_cache_headers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from draft.models import Draft, DraftCheckpoint, DraftHistoryRun
from draft.serializers.team_history import run_envelope, serialize_checkpoints
from tournament.services.recorded_scope import recorded_scope_reader
from tournament.state_types import RecordedScope

DEFAULT_PAGE_SIZE: int = 25
MAX_PAGE_SIZE: int = 100
MAX_RUNS: int = 100
_DIGITS = re.compile(r"\d+")


def _integer(request: Request, name: str, *, default: int, minimum: int) -> int:
    raw = request.query_params.get(name)
    if raw is None:
        return default
    if not _DIGITS.fullmatch(raw) or int(raw) < minimum:
        raise ValidationError({name: f"Must be an integer of at least {minimum}."})
    return int(raw)


def _page_params(request: Request) -> tuple[UUID | None, int, int]:
    limit = _integer(request, "limit", default=DEFAULT_PAGE_SIZE, minimum=1)
    if limit > MAX_PAGE_SIZE:
        raise ValidationError({"limit": f"Must be at most {MAX_PAGE_SIZE}."})
    cursor = _integer(request, "cursor", default=0, minimum=0)
    raw_run = request.query_params.get("run")
    if raw_run is None:
        return None, cursor, limit
    try:
        return UUID(raw_run), cursor, limit
    except ValueError as exc:
        raise ValidationError({"run": "Must be a run identifier."}) from exc


def _live_draft(draft_pk: int) -> dict[str, Any] | None:
    return (
        Draft.objects.nocache()
        .filter(pk=draft_pk)
        .values("tournament_id", "active_run_id")
        .first()
    )


def _bound(run: DraftHistoryRun, live: dict[str, Any] | None) -> bool:
    return live is None or run.tournament_id == live["tournament_id"]


def _respond(data: dict[str, Any]) -> Response:
    response = Response(data)
    add_never_cache_headers(response)
    return response


def _readable_runs(
    draft_pk: int,
    live: dict[str, Any] | None,
    can_read: Callable[[RecordedScope], bool],
) -> list[DraftHistoryRun]:
    runs = (
        DraftHistoryRun.objects.filter(draft_identity_id=draft_pk)
        .annotate(latest_sequence=Max("checkpoints__sequence"))
        .order_by("-recorded_at", "-pk")[:MAX_RUNS]
    )
    return [run for run in runs if _bound(run, live) and can_read(run.scope)]


@api_view(["GET"])
@permission_classes([AllowAny])
def draft_history(request: Request, draft_pk: int) -> Response:
    run_id, cursor, limit = _page_params(request)
    can_read = recorded_scope_reader(request.user)
    live = _live_draft(draft_pk)
    runs = _readable_runs(draft_pk, live, can_read)
    active_id = live["active_run_id"] if live else None
    by_id = {run.pk: run for run in runs}
    selected = by_id.get(run_id or active_id) or (
        runs[0] if runs and run_id is None else None
    )
    if selected is None:
        raise Http404
    page = list(
        DraftCheckpoint.objects.filter(run=selected, sequence__gt=cursor).order_by(
            "sequence"
        )[: limit + 1]
    )
    has_more = len(page) > limit
    page = page[:limit]
    checkpoints, states, people = serialize_checkpoints(page, can_read=can_read)
    return _respond(
        {
            "runs": [
                run_envelope(
                    run,
                    latest_sequence=run.latest_sequence,
                    is_active=run.pk == active_id,
                )
                for run in runs
            ],
            "run_id": str(selected.pk),
            "checkpoints": checkpoints,
            "states": states,
            "people": people,
            "next_cursor": page[-1].sequence if has_more else None,
        }
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def draft_checkpoint_detail(
    request: Request, draft_pk: int, checkpoint_id: UUID
) -> Response:
    checkpoint = (
        DraftCheckpoint.objects.select_related("run")
        .filter(pk=checkpoint_id, run__draft_identity_id=draft_pk)
        .first()
    )
    can_read = recorded_scope_reader(request.user)
    if (
        checkpoint is None
        or not _bound(checkpoint.run, _live_draft(draft_pk))
        or not can_read(checkpoint.run.scope)
    ):
        raise Http404
    [envelope], states, people = serialize_checkpoints(
        [checkpoint], can_read=can_read, include_pool_players=True
    )
    return _respond({"checkpoint": envelope, "states": states, "people": people})
