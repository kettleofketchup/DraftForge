from collections.abc import Collection, Mapping

from discordbot.permissions.flags import BIT, PermissionFlag
from discordbot.server_management.reconcile import (
    _MANAGE_ROLES,
    VOICE_TYPES,
    BotCtx,
    Channel,
    _explicit_manage_roles,
    _int,
    _overwrites,
)

CATEGORY_TYPE = 4
CHANNEL_NAME_MAX = 100
FALLBACK_CHANNEL_NAME = "Team"
_VIEW = BIT[PermissionFlag.VIEW_CHANNEL]


def _hides_everyone(channel: Channel | None, guild_id: str) -> bool:
    return channel is not None and any(
        str(o.get("id")) == guild_id
        and _int(o.get("type")) == 0
        and _int(o.get("deny")) & _VIEW
        for o in _overwrites(channel)
    )


def private_unapproved(
    channel: Channel,
    guild_id: str,
    approved: Collection[str],
    parent: Channel | None,
) -> bool:
    """Private relative to its managed category and never approved."""
    return (
        str(channel["id"]) not in approved
        and _hides_everyone(channel, guild_id)
        and not _hides_everyone(parent, guild_id)
    )


def live_category(channel: Channel | None, guild_id: str, category_id: str) -> bool:
    return (
        channel is not None
        and str(channel.get("id")) == category_id
        and str(channel.get("guild_id") or "") == guild_id
        and _int(channel.get("type")) == CATEGORY_TYPE
    )


def authorized_voice_channel(
    channel: Channel | None,
    guild_id: str,
    managed: Collection[str],
    excluded: Collection[str],
    expected_parent: str | None = None,
    *,
    approved: Collection[str] = (),
    channels: Mapping[str, Channel] | None = None,
) -> bool:
    if channel is None:
        return False
    parent = str(channel.get("parent_id") or "")
    if not (
        _int(channel.get("type")) in VOICE_TYPES
        and str(channel.get("guild_id") or "") == guild_id
        and str(channel["id"]) not in excluded
        and parent in managed
        and (expected_parent is None or parent == expected_parent)
    ):
        return False
    if channels is None:
        return not _hides_everyone(channel, guild_id) or str(channel["id"]) in approved
    return not private_unapproved(channel, guild_id, approved, channels.get(parent))


def inherit_ok(bot_ctx: BotCtx, category: Channel) -> list[tuple[str, int]]:
    if bot_ctx.is_owner or bot_ctx.is_admin:
        return []
    found: list[tuple[str, int]] = []
    for overwrite in _overwrites(category):
        bits = _int(overwrite.get("allow")) | _int(overwrite.get("deny"))
        bad = bits & ~bot_ctx.guild_bits
        if bits & _MANAGE_ROLES and not _explicit_manage_roles(bot_ctx, category):
            bad |= _MANAGE_ROLES
        if bad:
            found.append((str(overwrite.get("id")), bad))
    return found


def dedupe_channel_name(name: str, taken: set[str]) -> str:
    base = name.strip() or FALLBACK_CHANNEL_NAME
    used = {t.casefold() for t in taken}
    candidate = base[:CHANNEL_NAME_MAX]
    n = 2
    while candidate.casefold() in used:
        suffix = f" ({n})"
        candidate = base[: CHANNEL_NAME_MAX - len(suffix)].rstrip() + suffix
        n += 1
    return candidate
