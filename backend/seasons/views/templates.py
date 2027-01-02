from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from league.models import League
from seasons.api_schemas import SaveAsTemplate, SeasonTemplateWrite
from seasons.loaders import load_season
from seasons.models import SeasonTemplate
from seasons.permissions import require_manage
from seasons.selectors import seasons_enabled
from seasons.serializers.template import SeasonTemplateSerializer
from seasons.services import templates
from seasons.views.common import parse_body


def _load_league(request: Request, league_id: int) -> League:
    league = get_object_or_404(League, pk=league_id)
    if request.method != "GET" and not seasons_enabled(league):
        raise Http404
    require_manage(request, league)
    return league


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def league_templates(request: Request, league_id: int) -> Response:
    league = _load_league(request, league_id)
    if request.method == "POST":
        data = parse_body(SeasonTemplateWrite, request)
        template = templates.create_template(league, request.user, data)
        return Response(SeasonTemplateSerializer(template).data, status=201)
    rows = SeasonTemplate.objects.filter(league=league)
    return Response({"results": SeasonTemplateSerializer(rows, many=True).data})


@api_view(["PUT", "DELETE"])
@parser_classes([JSONParser])
def league_template(request: Request, league_id: int, template_id: int) -> Response:
    league = _load_league(request, league_id)
    template = get_object_or_404(
        SeasonTemplate.objects.select_related("league"),
        pk=template_id,
        league_id=league.pk,
    )
    if request.method == "DELETE":
        templates.delete_template(template, request.user)
        return Response(status=204)
    data = parse_body(SeasonTemplateWrite, request)
    template = templates.update_template(template, request.user, data)
    return Response(SeasonTemplateSerializer(template).data)


@api_view(["POST"])
@parser_classes([JSONParser])
def season_save_as_template(request: Request, season_id: int) -> Response:
    season = load_season(request, season_id, for_write=True)
    require_manage(request, season.league)
    data = parse_body(SaveAsTemplate, request)
    template = templates.save_as_template(season, request.user, data)
    return Response(SeasonTemplateSerializer(template).data, status=201)
