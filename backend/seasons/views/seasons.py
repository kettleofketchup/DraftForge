from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from league.models import League
from seasons.api_schemas import SeasonCreate, SeasonUpdate, TransitionRequest
from seasons.loaders import load_season
from seasons.models import Season
from seasons.models.choices import SeasonStatus
from seasons.permissions import can_manage, require_manage
from seasons.selectors import seasons_enabled, with_team_count
from seasons.serializers.season import (
    SeasonDetailSerializer,
    SeasonListItemSerializer,
)
from seasons.services import lifecycle
from seasons.views.common import parse_body


def season_detail_response(
    request: Request, season_id: int, status: int = 200
) -> Response:
    season = (
        with_team_count(Season.objects.select_related("league"))
        .prefetch_related("divisions")
        .get(pk=season_id)
    )
    data = SeasonDetailSerializer(season, context={"request": request}).data
    return Response(data, status=status)


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def league_seasons(request: Request, league_id: int) -> Response:
    league = get_object_or_404(League, pk=league_id)
    manage = can_manage(request.user, league)
    if request.method == "POST":
        if not seasons_enabled(league):
            raise Http404
        require_manage(request, league)
        data = parse_body(SeasonCreate, request)
        season = lifecycle.create_season(league, request.user, data)
        return season_detail_response(request, season.pk, status=201)

    seasons = with_team_count(
        Season.objects.filter(league=league).select_related("league")
    ).order_by("-number")
    if not manage:
        seasons = seasons.exclude(status=SeasonStatus.DRAFT)
    results = SeasonListItemSerializer(
        seasons, many=True, context={"request": request}
    ).data
    return Response({"viewer": {"can_manage": manage}, "results": results})


@api_view(["GET", "PATCH", "DELETE"])
@parser_classes([JSONParser])
def season_detail(request: Request, season_id: int) -> Response:
    if request.method == "GET":
        season = load_season(request, season_id)
        return season_detail_response(request, season.pk)

    season = load_season(request, season_id, for_write=True)
    require_manage(request, season.league)
    if request.method == "DELETE":
        lifecycle.delete_season(season, request.user)
        return Response(status=204)
    data = parse_body(SeasonUpdate, request)
    lifecycle.update_season(season, request.user, data)
    return season_detail_response(request, season.pk)


@api_view(["POST"])
@parser_classes([JSONParser])
def season_transition(request: Request, season_id: int) -> Response:
    season = load_season(request, season_id, for_write=True)
    require_manage(request, season.league)
    data = parse_body(TransitionRequest, request)
    lifecycle.transition(season, data.to, request.user)
    return season_detail_response(request, season.pk)
