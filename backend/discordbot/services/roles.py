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


def _fetch_guild_roles(guild_id: str) -> list[dict[str, Any]]:
    """Fetch a guild's roles, excluding @everyone and managed roles."""
    url = f"{settings.DISCORD_API_BASE_URL}/guilds/{guild_id}/roles"
    headers = {"Authorization": f"Bot {settings.DISCORD_BOT_TOKEN}"}
    response = requests.get(url, headers=headers, timeout=10)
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


def with_above_bot(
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


def invalidate_guild_roles(guild_id: str) -> None:
    cache.delete(f"discord_roles_{guild_id}")


def guild_roles(guild_id: str, *, refresh: bool = False) -> list[dict[str, Any]]:
    """Get roles with Redis cache. Raises when Discord cannot be read."""
    if refresh:
        invalidate_guild_roles(guild_id)
    cache_key = f"discord_roles_{guild_id}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    roles = _fetch_guild_roles(guild_id)
    cache.set(cache_key, roles, timeout=ROLES_CACHE_TTL)
    return roles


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

    try:
        roles = guild_roles(org.discord_server_id, refresh=refresh)
    except Exception as e:
        log.error(
            "roles_fetch_failed",
            system="discord",
            subsystem="roles",
            org_id=org.pk,
            error=str(e),
        )
        return Response({"error": "Failed to fetch Discord roles"}, status=502)

    return Response({"roles": with_above_bot(org.discord_server_id, roles, refresh)})
