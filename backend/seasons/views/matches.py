from django.db.models import Q
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from seasons import errors
from seasons.api_schemas import ScheduleGenerate
from seasons.loaders import load_match, load_season
from seasons.models import SeasonMatch
from seasons.permissions import require_manage
from seasons.serializers.match import (
    SeasonMatchSerializer,
    build_match_viewer,
    with_match_details,
)
from seasons.services import schedule
from seasons.types import MATCH_STAGES
from seasons.views.common import parse_body

INT_FILTERS: dict[str, str] = {
    "round": "round",
    "division": "division_id",
}


def _int_param(request: Request, name: str) -> int | None:
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return None
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value < 1:
        raise errors.season_error(
            errors.INVALID_REQUEST, f"{name} must be a positive integer."
        )
    return value


@api_view(["GET"])
def season_matches(request: Request, season_id: int) -> Response:
    season = load_season(request, season_id)
    matches = SeasonMatch.objects.filter(season=season)
    stage = request.query_params.get("stage")
    if stage:
        if stage not in MATCH_STAGES:
            raise errors.season_error(errors.INVALID_REQUEST, "Unknown stage.")
        matches = matches.filter(stage=stage)
    for param, column in INT_FILTERS.items():
        value = _int_param(request, param)
        if value is not None:
            matches = matches.filter(**{column: value})
    team = _int_param(request, "team")
    if team is not None:
        matches = matches.filter(Q(team_a_id=team) | Q(team_b_id=team))
    viewer = build_match_viewer(request.user, season)
    data = SeasonMatchSerializer(
        with_match_details(matches), many=True, context={"viewer": viewer}
    ).data
    return Response(data)


@api_view(["GET"])
def season_match(request: Request, season_id: int, match_id: int) -> Response:
    season = load_season(request, season_id)
    match = load_match(season, match_id)
    match = with_match_details(SeasonMatch.objects.filter(pk=match.pk)).get()
    viewer = build_match_viewer(request.user, season)
    return Response(SeasonMatchSerializer(match, context={"viewer": viewer}).data)


@api_view(["POST"])
@parser_classes([JSONParser])
def schedule_generate(request: Request, season_id: int) -> Response:
    season = load_season(request, season_id, for_write=True)
    require_manage(request, season.league)
    data = parse_body(ScheduleGenerate, request)
    created = schedule.generate(season, request.user, expected_round=data.round)
    matches = with_match_details(
        SeasonMatch.objects.filter(pk__in=[m.pk for m in created])
    )
    viewer = build_match_viewer(request.user, season)
    payload = SeasonMatchSerializer(matches, many=True, context={"viewer": viewer}).data
    return Response(payload, status=201)
