from collections.abc import Callable
from typing import Any

from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from discordbot.permissions.schemas import ActionKind, PermissionChecksRequest
from discordbot.services import channels, permissions, roles
from league.models import League
from org.models import Organization
from seasons import errors
from seasons.loaders import load_managed_league
from seasons.services.notifications import discord_organization
from seasons.views.common import parse_body
from telemetry.logging import get_logger

log = get_logger(__name__)

POST_CHANNEL_TYPES: frozenset[int] = frozenset({0, 5})
CHECK_ACTIONS: frozenset[ActionKind] = frozenset({ActionKind.ANNOUNCEMENT})


def _linked_organization(league: League) -> Organization:
    organization = discord_organization(league)
    if organization is None:
        raise errors.season_error(
            errors.DISCORD_NOT_LINKED,
            "This league's organization has no Discord server.",
        )
    return organization


def _fetch(
    league: League, kind: str, load: Callable[[], list[dict[str, Any]]]
) -> list[dict[str, Any]]:
    try:
        return load()
    except Exception as exc:
        log.error(
            "season_discord_list_failed",
            system="seasons",
            subsystem="notifications",
            league_id=league.pk,
            kind=kind,
            error=str(exc),
        )
        raise errors.season_unavailable(
            errors.DISCORD_UNAVAILABLE, "Discord did not respond. Try again shortly."
        ) from exc


def _wants_refresh(request: Request) -> bool:
    return request.query_params.get("refresh") == "true"


@api_view(["GET"])
def league_discord_channels(request: Request, league_id: int) -> Response:
    league = load_managed_league(request, league_id)
    guild_id = _linked_organization(league).discord_server_id
    found = _fetch(
        league,
        "channels",
        lambda: channels.guild_channels(
            guild_id, "text", refresh=_wants_refresh(request)
        ),
    )
    return Response({"channels": [c for c in found if c["type"] in POST_CHANNEL_TYPES]})


@api_view(["GET"])
def league_discord_roles(request: Request, league_id: int) -> Response:
    league = load_managed_league(request, league_id)
    guild_id = _linked_organization(league).discord_server_id
    refresh = _wants_refresh(request)
    found = _fetch(
        league, "roles", lambda: roles.guild_roles(guild_id, refresh=refresh)
    )
    mentionable = [role for role in found if role["mentionable"]]
    return Response({"roles": roles.with_above_bot(guild_id, mentionable, refresh)})


@api_view(["POST"])
@parser_classes([JSONParser])
def league_discord_permission_checks(request: Request, league_id: int) -> Response:
    league = load_managed_league(request, league_id)
    organization = _linked_organization(league)
    body = parse_body(PermissionChecksRequest, request)
    return permissions.run_preview(request, organization, body, CHECK_ACTIONS)
