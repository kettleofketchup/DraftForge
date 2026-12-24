from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from league.models import League
from seasons.models import LeagueSeasonSettings
from seasons.permissions import IsLeagueSeasonAdmin
from telemetry.logging import get_logger

log = get_logger(__name__)


@api_view(["GET", "PUT"])
@parser_classes([JSONParser])
@permission_classes([IsLeagueSeasonAdmin])
def league_season_settings(request: Request, league_id: int) -> Response:
    league = get_object_or_404(League, pk=league_id)
    if request.method == "GET":
        row = LeagueSeasonSettings.objects.filter(league=league).first()
        return Response({"enabled": bool(row and row.enabled)})

    data = request.data
    enabled = data.get("enabled") if isinstance(data, dict) else None
    if not isinstance(enabled, bool):
        return Response(
            {"detail": "enabled must be true or false.", "code": "invalid_settings"},
            status=400,
        )
    with transaction.atomic():
        row, _ = LeagueSeasonSettings.objects.select_for_update().get_or_create(
            league=league
        )
        previous = row.enabled
        row.enabled = enabled
        row.updated_by = request.user
        row.save(update_fields=["enabled", "updated_by", "updated_at"])
    log.info(
        "seasons_toggled",
        system="seasons",
        subsystem="settings",
        league_id=league.pk,
        enabled=enabled,
        previous=previous,
        actor_id=request.user.pk,
    )
    return Response({"enabled": row.enabled})
