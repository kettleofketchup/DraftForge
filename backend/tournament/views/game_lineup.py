"""Game lineup lock/correction writes and recorded-scope revision reads."""

import base64
import binascii
import re
from typing import Any
from uuid import UUID

from django.contrib.auth.models import AnonymousUser
from django.http import Http404
from django.utils.cache import add_never_cache_headers
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from app.models import CustomUser
from events.overrides import REASON_MAX_LENGTH
from tournament.models import Game, GameLineupRevision
from tournament.permissions import can_edit_tournament, can_manage_game
from tournament.serializers.game import BracketGameSerializer
from tournament.serializers.game_lineup import (
    Reader,
    revision_envelope,
    revision_queryset,
    serialize_revisions,
)
from tournament.services.game_lineup import correct_game_lineup, lock_game_lineup
from tournament.services.recorded_scope import (
    recorded_scope_manager,
    recorded_scope_reader,
)

DEFAULT_PAGE_SIZE: int = 25
MAX_PAGE_SIZE: int = 100
_DIGITS = re.compile(r"\d+")


class LockLineupSerializer(serializers.Serializer):
    expected_version = serializers.IntegerField(min_value=0)


class CorrectLineupSerializer(LockLineupSerializer):
    reason = serializers.CharField(max_length=REASON_MAX_LENGTH)
    radiant_team_id = serializers.IntegerField(
        min_value=1, required=False, allow_null=True
    )
    dire_team_id = serializers.IntegerField(
        min_value=1, required=False, allow_null=True
    )


def _respond(data: dict[str, Any], code: int = status.HTTP_200_OK) -> Response:
    response = Response(data, status=code)
    add_never_cache_headers(response)
    return response


def _can_write(user: CustomUser | AnonymousUser, game: Game) -> bool:
    if game.tournament is not None:
        return can_edit_tournament(user, game.tournament)
    return can_manage_game(user, game)


def _writable_game(request: Request, game_id: int) -> Game | Response:
    game = (
        Game.objects.nocache()
        .select_related("tournament__league", "league")
        .filter(pk=game_id)
        .first()
    )
    if game is None:
        return Response({"error": "Game not found"}, status=status.HTTP_404_NOT_FOUND)
    if not _can_write(request.user, game):
        return Response(
            {"error": "You do not have permission to change this game's lineup"},
            status=status.HTTP_403_FORBIDDEN,
        )
    return game


def _write_response(request: Request, revision: GameLineupRevision) -> Response:
    revision = revision_queryset().get(pk=revision.pk)
    game = (
        Game.objects.nocache()
        .select_related(
            "radiant_team",
            "dire_team",
            "winning_team",
            "active_lineup__radiant_state",
            "active_lineup__dire_state",
        )
        .get(pk=revision.game_identity_id)
    )
    context = {"request": request}
    return _respond(
        {
            "lineup": revision_envelope(
                revision,
                can_read=recorded_scope_reader(request.user),
                can_manage=recorded_scope_manager(request.user),
            ),
            "game": BracketGameSerializer(game, context=context).data,
        }
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def lock_lineup(request: Request, game_id: int) -> Response:
    game = _writable_game(request, game_id)
    if isinstance(game, Response):
        return game
    body = LockLineupSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    revision = lock_game_lineup(
        game.pk,
        expected_version=body.validated_data["expected_version"],
        actor_id=request.user.pk,
    )
    return _write_response(request, revision)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def correct_lineup(request: Request, game_id: int) -> Response:
    game = _writable_game(request, game_id)
    if isinstance(game, Response):
        return game
    body = CorrectLineupSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    data = body.validated_data
    revision = correct_game_lineup(
        game.pk,
        expected_version=data["expected_version"],
        actor_id=request.user.pk,
        reason=data["reason"],
        radiant_team_id=data.get("radiant_team_id"),
        dire_team_id=data.get("dire_team_id"),
    )
    return _write_response(request, revision)


def encode_cursor(game_id: int, version: int) -> str:
    raw = f"{game_id}:{version}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(raw: str, game_id: int) -> int:
    invalid = ValidationError({"cursor": "Invalid cursor."})
    try:
        text = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode()
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise invalid from exc
    game_part, _, version_part = text.partition(":")
    if (
        not _DIGITS.fullmatch(game_part)
        or not _DIGITS.fullmatch(version_part)
        or int(game_part) != game_id
    ):
        raise invalid
    return int(version_part)


def _limit(request: Request) -> int:
    raw = request.query_params.get("limit")
    if raw is None:
        return DEFAULT_PAGE_SIZE
    if not _DIGITS.fullmatch(raw) or not 1 <= int(raw) <= MAX_PAGE_SIZE:
        raise ValidationError(
            {"limit": f"Must be an integer from 1 to {MAX_PAGE_SIZE}."}
        )
    return int(raw)


def _live_game(game_id: int) -> dict[str, Any] | None:
    return (
        Game.objects.nocache()
        .filter(pk=game_id)
        .values("tournament_id", "active_lineup_id", "lineup_version")
        .first()
    )


def _bound(revision: GameLineupRevision, live: dict[str, Any] | None) -> bool:
    return live is None or revision.tournament_id == live["tournament_id"]


def _revision_reader(
    live: dict[str, Any] | None, can_read: Reader, can_manage: Reader
) -> Reader:
    """A deleted game's retained revisions are recorded-staff-only."""
    return can_read if live is not None else can_manage


def _active(
    live: dict[str, Any] | None, readable: dict[Any, GameLineupRevision]
) -> dict[str, Any]:
    active_id = live["active_lineup_id"] if live else None
    if active_id is None or active_id not in readable:
        return {"active_revision_id": None, "active_version": None}
    return {
        "active_revision_id": str(active_id),
        "active_version": readable[active_id].version,
    }


def _active_revision(
    live: dict[str, Any] | None, can_read: Reader
) -> dict[Any, GameLineupRevision]:
    if live is None or live["active_lineup_id"] is None:
        return {}
    revision = (
        GameLineupRevision.objects.filter(pk=live["active_lineup_id"])
        .only("pk", "version", "organization_id", "league_id", "tournament_id")
        .first()
    )
    if revision is None or not can_read(revision.scope):
        return {}
    return {revision.pk: revision}


@api_view(["GET"])
@permission_classes([AllowAny])
def lineup_history(request: Request, game_id: int) -> Response:
    limit = _limit(request)
    raw_cursor = request.query_params.get("cursor")
    before = None if raw_cursor is None else _decode_cursor(raw_cursor, game_id)
    can_read = recorded_scope_reader(request.user)
    can_manage = recorded_scope_manager(request.user)
    live = _live_game(game_id)
    candidates = revision_queryset().filter(game_identity_id=game_id)
    if before is not None:
        candidates = candidates.filter(version__lt=before)
    scanned = list(candidates.order_by("-version")[: limit + 1])
    has_more = len(scanned) > limit
    scanned = scanned[:limit]
    allowed = _revision_reader(live, can_read, can_manage)
    page = [r for r in scanned if _bound(r, live) and allowed(r.scope)]
    if live is None and before is None and not page:
        raise Http404
    revisions, states, people = serialize_revisions(
        page, can_read=can_read, can_manage=can_manage
    )
    return _respond(
        {
            "game_id": game_id,
            "revisions": revisions,
            "states": states,
            "people": people,
            **_active(live, _active_revision(live, can_read)),
            "next_cursor": (
                encode_cursor(game_id, scanned[-1].version) if has_more else None
            ),
        }
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def lineup_revision_detail(
    request: Request, game_id: int, revision_id: UUID
) -> Response:
    revision = (
        revision_queryset().filter(pk=revision_id, game_identity_id=game_id).first()
    )
    can_read = recorded_scope_reader(request.user)
    can_manage = recorded_scope_manager(request.user)
    live = _live_game(game_id)
    allowed = _revision_reader(live, can_read, can_manage)
    if revision is None or not _bound(revision, live) or not allowed(revision.scope):
        raise Http404
    [envelope], states, people = serialize_revisions(
        [revision], can_read=can_read, can_manage=can_manage
    )
    return _respond(
        {
            "game_id": game_id,
            "revision": envelope,
            "states": states,
            "people": people,
            **_active(live, _active_revision(live, can_read)),
        }
    )
