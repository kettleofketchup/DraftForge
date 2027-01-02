"""Discord role listing with Redis caching."""

from typing import Any

import requests
from django.conf import settings
from django.core.cache import cache
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from discordbot.permissions.evaluate import top_role
from discordbot.permissions.hierarchy import hierarchy_ok
from discordbot.permissions.reader import SnapshotReader, source_for
from org.models import Organization
from org.permissions import has_org_staff_access
from telemetry.logging import get_logger

log = get_logger(__name__)

ROLES_CACHE_TTL = 600  # 10 minutes
ROLES_UNAVAILABLE_TTL = 60
DISPLAY_FETCH_TIMEOUT = 3


def _fetch_guild_roles(guild_id: str, timeout: float = 10) -> list[dict[str, Any]]:
    """Fetch a guild's roles, excluding @everyone and managed roles."""
    url = f"{settings.DISCORD_API_BASE_URL}/guilds/{guild_id}/roles"
    headers = {"Authorization": f"Bot {settings.DISCORD_BOT_TOKEN}"}
    response = requests.get(url, headers=headers, timeout=timeout)
    response.raise_for_status()

    roles = response.json()

    # Filter out @everyone (id == guild_id) and managed bot roles
    return [
        {
            "id": role["id"],
            "name": role["name"],
            "color": role["color"],
            "mentionable": role.get("mentionable", False),
            "position": role.get("position", 0),
            "permissions": str(role.get("permissions") or "0"),
        }
        for role in roles
        if role["id"] != guild_id  # Exclude @everyone
        and not role.get("managed", False)  # Exclude bot-managed roles
    ]


def _with_above_bot(
    guild_id: str, roles: list[dict[str, Any]], refresh: bool
) -> list[dict[str, Any]]:
    try:
        bundle = SnapshotReader(source_for(guild_id)).guild_bundle(guild_id, refresh)
    except ValueError:
        return [{**role, "above_bot": True} for role in roles]
    guild, member = bundle.guild, bundle.member
    top = top_role(guild, member) if guild and member and not bundle.error else None
    is_owner = bool(guild and member and member.user_id == guild.owner_id)
    return [
        {
            **role,
            "above_bot": not is_owner
            and (
                top is None
                or not hierarchy_ok(
                    top.position,
                    top.id,
                    int(role.get("position") or 0),
                    str(role["id"]),
                    False,
                )
            ),
        }
        for role in roles
    ]


def _unavailable_key(guild_id: str) -> str:
    return f"discord_roles_unavailable_{guild_id}"


def invalidate_guild_roles(guild_id: str) -> None:
    cache.delete_many([f"discord_roles_{guild_id}", _unavailable_key(guild_id)])


def _get_roles_cached(guild_id: str, timeout: float = 10) -> list[dict[str, Any]]:
    """Get roles with Redis cache."""
    cache_key = f"discord_roles_{guild_id}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    roles = _fetch_guild_roles(guild_id, timeout=timeout)
    cache.set(cache_key, roles, timeout=ROLES_CACHE_TTL)
    return roles


def guild_role_display(guild_id: str, role_ids: set[str]) -> dict[str, tuple[str, int]]:
    """Name and colour of the requested roles; {} when Discord is unreachable."""
    if cache.get(_unavailable_key(guild_id)):
        return {}
    try:
        roles = _get_roles_cached(guild_id, timeout=DISPLAY_FETCH_TIMEOUT)
    except requests.RequestException:
        cache.set(_unavailable_key(guild_id), True, timeout=ROLES_UNAVAILABLE_TTL)
        log.warning(
            "guild_roles_unavailable",
            system="events",
            subsystem="rosters",
            guild_id=guild_id,
        )
        return {}
    return {
        str(role["id"]): (role["name"], int(role.get("color", 0)))
        for role in roles
        if str(role["id"]) in role_ids
    }


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_discord_roles(request: Request, pk: int) -> Response:
    """List non-managed roles except @everyone for an organization's Discord server.

    GET /api/discord/organizations/<pk>/roles/
    Query params:
        refresh=true -- bust cache and re-fetch from Discord
    """
    try:
        org = Organization.objects.get(pk=pk)
    except Organization.DoesNotExist:
        return Response({"error": "Organization not found"}, status=404)

    if not has_org_staff_access(request.user, org):
        return Response({"error": "Permission denied"}, status=403)

    if not org.discord_server_id:
        return Response(
            {"error": "Organization has no Discord server configured"}, status=400
        )

    refresh = request.query_params.get("refresh") == "true"
    if refresh:
        invalidate_guild_roles(org.discord_server_id)

    try:
        roles = _get_roles_cached(org.discord_server_id)
    except Exception as e:
        log.error(
            "roles_fetch_failed",
            system="discord",
            subsystem="roles",
            org_id=org.pk,
            error=str(e),
        )
        return Response({"error": "Failed to fetch Discord roles"}, status=502)

    return Response({"roles": _with_above_bot(org.discord_server_id, roles, refresh)})
