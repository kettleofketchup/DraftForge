from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from seasons.api_schemas import DivisionCreate, DivisionUpdate
from seasons.loaders import load_division, load_season
from seasons.permissions import require_manage
from seasons.serializers.season import DivisionSerializer
from seasons.services import lifecycle
from seasons.views.common import parse_body


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def season_divisions(request: Request, season_id: int) -> Response:
    if request.method == "GET":
        season = load_season(request, season_id)
        return Response(DivisionSerializer(season.divisions.all(), many=True).data)

    season = load_season(request, season_id, for_write=True)
    require_manage(request, season.league)
    data = parse_body(DivisionCreate, request)
    division = lifecycle.create_division(season, request.user, data)
    return Response(DivisionSerializer(division).data, status=201)


@api_view(["PATCH", "DELETE"])
@parser_classes([JSONParser])
def season_division(request: Request, season_id: int, division_id: int) -> Response:
    season = load_season(request, season_id, for_write=True)
    require_manage(request, season.league)
    division = load_division(season, division_id)
    division.season = season
    if request.method == "DELETE":
        lifecycle.delete_division(division, request.user)
        return Response(status=204)
    data = parse_body(DivisionUpdate, request)
    division = lifecycle.update_division(division, request.user, data)
    return Response(DivisionSerializer(division).data)
