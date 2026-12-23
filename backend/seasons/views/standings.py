from django.utils import timezone
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from seasons.loaders import load_season
from seasons.models import SeasonMatch
from seasons.models.choices import MatchStage, SeasonStatus
from seasons.permissions import build_match_viewer, require_manage
from seasons.serializers.match import SeasonMatchSerializer, with_match_details
from seasons.serializers.standings import standings_payload
from seasons.services import lifecycle, playoffs


@api_view(["GET"])
def season_standings(request: Request, season_id: int) -> Response:
    season = load_season(request, season_id)
    return Response(standings_payload(season, timezone.now()))


@api_view(["POST"])
@parser_classes([JSONParser])
def playoffs_generate(request: Request, season_id: int) -> Response:
    season = load_season(request, season_id, for_write=True)
    require_manage(request, season.league)
    if season.status == SeasonStatus.REGULAR_SEASON:
        lifecycle.transition(season, SeasonStatus.PLAYOFFS, request.user)
    else:
        playoffs.retry_generate(season, request.user)
    season.refresh_from_db()
    matches = with_match_details(
        SeasonMatch.objects.filter(season=season, stage=MatchStage.PLAYOFF)
    )
    viewer = build_match_viewer(request.user, season)
    payload = SeasonMatchSerializer(
        matches, many=True, context={"viewer": viewer, "season": season}
    ).data
    return Response(payload, status=201)
