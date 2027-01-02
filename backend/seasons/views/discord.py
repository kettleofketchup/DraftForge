from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from discordbot.permissions.schemas import ActionKind, PermissionChecksRequest
from discordbot.services import permissions, roles
from seasons.loaders import load_managed_league
from seasons.notices.targets import linked_organization, post_channels, post_roles
from seasons.views.common import parse_body

CHECK_ACTIONS: frozenset[ActionKind] = frozenset({ActionKind.ANNOUNCEMENT})


def _wants_refresh(request: Request) -> bool:
    return request.query_params.get("refresh") == "true"


@api_view(["GET"])
def league_discord_channels(request: Request, league_id: int) -> Response:
    league = load_managed_league(request, league_id)
    guild_id = linked_organization(league).discord_server_id
    found = post_channels(league, guild_id, refresh=_wants_refresh(request))
    return Response({"channels": found})


@api_view(["GET"])
def league_discord_roles(request: Request, league_id: int) -> Response:
    league = load_managed_league(request, league_id)
    guild_id = linked_organization(league).discord_server_id
    refresh = _wants_refresh(request)
    found = post_roles(league, guild_id, refresh=refresh)
    return Response({"roles": roles.with_above_bot(guild_id, found, refresh)})


@api_view(["POST"])
@parser_classes([JSONParser])
def league_discord_permission_checks(request: Request, league_id: int) -> Response:
    league = load_managed_league(request, league_id)
    organization = linked_organization(league)
    body = parse_body(PermissionChecksRequest, request)
    return permissions.run_preview(request, organization, body, CHECK_ACTIONS)
