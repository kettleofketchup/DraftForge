from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from seasons.api_schemas import NotificationOptionsOut, SeasonNotificationsOut
from seasons.loaders import load_managed_league, load_season
from seasons.notices.config import resolve_config
from seasons.notices.schemas import NotificationConfig, default_notifications
from seasons.permissions import require_manage
from seasons.services.notifications import notification_catalog, update_notifications
from seasons.views.common import parse_body


@api_view(["GET"])
def league_notification_options(request: Request, league_id: int) -> Response:
    league = load_managed_league(request, league_id)
    options = NotificationOptionsOut(
        catalog=notification_catalog(league.organization),
        defaults=resolve_config(default_notifications()),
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
    out = SeasonNotificationsOut(config=resolve_config(season.notifications))
    return Response(out.model_dump(mode="json"))
