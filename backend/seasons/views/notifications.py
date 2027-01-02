from django.http import Http404
from rest_framework.decorators import api_view, parser_classes
from rest_framework.exceptions import NotAuthenticated
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from seasons.api_schemas import (
    MyNotificationsBody,
    NotificationOptionsOut,
    SeasonNotificationsOut,
)
from seasons.loaders import load_managed_league, load_season
from seasons.notices.config import resolve_config
from seasons.notices.schemas import NotificationConfig, default_notifications
from seasons.notices.targets import discord_organization
from seasons.permissions import require_manage
from seasons.services.notifications import (
    my_notification_state,
    notice_problems,
    notification_catalog,
    set_updates_muted,
    update_notifications,
)
from seasons.views.common import parse_body


@api_view(["GET"])
def league_notification_options(request: Request, league_id: int) -> Response:
    league = load_managed_league(request, league_id)
    options = NotificationOptionsOut(
        catalog=notification_catalog(league.organization),
        defaults=resolve_config(default_notifications()),
        discord_linked=discord_organization(league) is not None,
    )
    return Response(options.model_dump(mode="json"))


@api_view(["GET", "PUT"])
@parser_classes([JSONParser])
def season_notifications(request: Request, season_id: int) -> Response:
    write = request.method == "PUT"
    season = load_season(request, season_id, for_write=write)
    require_manage(request, season.league)
    if write:
        data = parse_body(NotificationConfig, request)
        season = update_notifications(season, request.user, data)
    out = SeasonNotificationsOut(
        config=resolve_config(season.notifications), problems=notice_problems(season)
    )
    return Response(out.model_dump(mode="json"))


@api_view(["GET", "PUT"])
@parser_classes([JSONParser])
def my_notifications(request: Request, season_id: int) -> Response:
    season = load_season(request, season_id)
    if not request.user or not request.user.is_authenticated:
        raise NotAuthenticated
    organization = season.league.organization
    if organization is None:
        raise Http404
    if request.method == "PUT":
        data = parse_body(MyNotificationsBody, request)
        set_updates_muted(request.user, organization, data.updates_muted)
    out = my_notification_state(request.user, organization)
    return Response(out.model_dump(mode="json"))
