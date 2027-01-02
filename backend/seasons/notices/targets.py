"""Which Discord channels and roles a season's posts may use."""

from collections.abc import Callable
from typing import Any

from discordbot.services import channels, roles
from league.models import League
from org.models import Organization
from seasons import errors
from seasons.notices.schemas import NotificationConfig
from telemetry.logging import get_logger

log = get_logger(__name__)

# Text and announcement channels.
POST_CHANNEL_TYPES: frozenset[int] = frozenset({0, 5})


def discord_organization(league: League) -> Organization | None:
    organization = league.organization
    if organization is None or not organization.discord_server_id:
        return None
    return organization


def linked_organization(league: League) -> Organization:
    organization = discord_organization(league)
    if organization is None:
        raise errors.season_error(
            errors.DISCORD_NOT_LINKED,
            "This league's organization has no Discord server.",
        )
    return organization


def fetch_list(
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


def post_channels(
    league: League, guild_id: str, *, refresh: bool = False
) -> list[dict[str, Any]]:
    found = fetch_list(
        league,
        "channels",
        lambda: channels.guild_channels(guild_id, "text", refresh=refresh),
    )
    return [channel for channel in found if channel["type"] in POST_CHANNEL_TYPES]


def post_roles(
    league: League, guild_id: str, *, refresh: bool = False
) -> list[dict[str, Any]]:
    """Only roles anyone may mention: a league admin must not gain a staff ping."""
    found = fetch_list(
        league, "roles", lambda: roles.guild_roles(guild_id, refresh=refresh)
    )
    return [role for role in found if role["mentionable"]]


def _new_ids(
    data: NotificationConfig, stored: NotificationConfig | None
) -> tuple[set[str], set[str]]:
    """Channel and role ids that differ from what the same entry stores."""
    before = {} if stored is None else {m.key: m for m in stored.messages}
    channel_ids: set[str | None] = set()
    role_ids: set[str | None] = set()
    if stored is None or data.channel_id != stored.channel_id:
        channel_ids.add(data.channel_id)
    for message in data.messages:
        old = before.get(message.key)
        if old is None or message.channel_id != old.channel_id:
            channel_ids.add(message.channel_id)
        if old is None or message.mention_role_id != old.mention_role_id:
            role_ids.add(message.mention_role_id)
    return {i for i in channel_ids if i}, {i for i in role_ids if i}


def validate_targets(
    league: League, data: NotificationConfig, stored: NotificationConfig | None
) -> None:
    """Check changed ids with Discord. ``data`` must already be normalized, and
    the caller must hold no lock."""
    channel_ids, role_ids = _new_ids(data, stored)
    if not channel_ids and not role_ids:
        return
    guild_id = linked_organization(league).discord_server_id
    if channel_ids:
        known = {c["id"] for c in post_channels(league, guild_id)}
        if not channel_ids <= known:
            known = {c["id"] for c in post_channels(league, guild_id, refresh=True)}
        if not channel_ids <= known:
            raise errors.season_error(
                errors.UNKNOWN_CHANNEL,
                "Choose a text or announcement channel of the organization's server.",
            )
    if role_ids and not role_ids <= {r["id"] for r in post_roles(league, guild_id)}:
        raise errors.season_error(
            errors.UNKNOWN_ROLE,
            "Choose a role that Discord allows anyone to mention.",
        )


def mentionable_role(guild_id: str, role_id: str) -> bool | None:
    """None when it cannot be checked."""
    try:
        found = roles.guild_roles(guild_id)
    except Exception as exc:
        log.warning(
            "season_role_check_failed",
            system="seasons",
            subsystem="notices",
            guild_id=guild_id,
            error=str(exc),
        )
        return None
    return any(role["id"] == role_id and role["mentionable"] for role in found)
