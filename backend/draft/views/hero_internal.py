"""Internal hero draft endpoints for celery workers (InternalServiceAuth)."""

from collections import Counter

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.request import Request
from rest_framework.response import Response

from common.cache_utils import invalidate_after_commit
from common.internal_api.auth import InternalServiceAuth, IsInternalService
from draft.catalogs.validation import ConfigurationError
from draft.models import HeroDraft
from draft.services.configuration.resolution import configuration_for_new_game
from draft.services.hero import new_herodraft_for_game
from telemetry.logging import get_logger
from tournament.broadcast import bracket_changed_on_commit
from tournament.models import Game

log = get_logger(__name__)
_auth = [InternalServiceAuth]
_perm = [IsInternalService]


@api_view(["GET"])
@authentication_classes(_auth)
@permission_classes(_perm)
def list_auto_herodraft_games(request: Request) -> Response:
    """Return ready games whose owner configuration permits new drafts."""
    games = (
        Game.objects.nocache()
        .filter(
            tournament__auto_create_hero_drafts=True,
            tournament__state="in_progress",
            radiant_team__captain__isnull=False,
            dire_team__captain__isnull=False,
            herodraft__isnull=True,
        )
        .select_related("tournament", "radiant_team", "dire_team")
        .order_by("pk")
    )
    eligible: list[dict[str, object]] = []
    skipped: Counter[tuple[int, str]] = Counter()
    for game in games:
        try:
            configuration_for_new_game(game)
        except ConfigurationError as exc:
            skipped[(game.tournament_id, exc.code)] += 1
            continue
        eligible.append(
            {
                "id": game.pk,
                "tournament_id": game.tournament_id,
                "discord_send_herodraft_link": game.tournament.discord_send_herodraft_link,
                "radiant_team_id": game.radiant_team_id,
                "radiant_team_name": game.radiant_team.name,
                "dire_team_id": game.dire_team_id,
                "dire_team_name": game.dire_team.name,
                "round": game.round,
                "has_captains": True,
            }
        )
    for (tournament_id, reason), count in skipped.items():
        log.warning(
            "herodraft_sweep_skipped",
            system="herodraft",
            subsystem="configuration",
            tournament_id=tournament_id,
            reason=reason,
            skipped_games=count,
        )
    return Response(eligible)


@api_view(["POST"])
@authentication_classes(_auth)
@permission_classes(_perm)
def create_herodraft_for_game(request: Request, game_id: int) -> Response:
    """Create once under the shared Game lock; existing snapshots stay unchanged."""
    with transaction.atomic():
        game = get_object_or_404(Game.objects.nocache().select_for_update(), pk=game_id)
        existing = HeroDraft.objects.nocache().filter(game_id=game.pk).first()
        if existing is not None:
            return Response({"id": existing.pk, "created": False})

        herodraft = new_herodraft_for_game(game)
        invalidate_after_commit(game)
        bracket_changed_on_commit(game.tournament_id, game.pk)

    return Response(
        {"id": herodraft.pk, "created": True},
        status=status.HTTP_201_CREATED,
    )
