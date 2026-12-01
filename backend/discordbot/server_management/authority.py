"""Discord-side authority checks for adopting roles and categories."""

from datetime import UTC, datetime
from typing import Any

from discordbot.permissions import schemas as perm
from discordbot.permissions.effective import (
    Effective,
    channel_permissions,
    guild_permissions,
)
from discordbot.permissions.evaluate import top_role
from discordbot.permissions.flags import BIT
from discordbot.permissions.flags import PermissionFlag as F
from discordbot.permissions.hierarchy import hierarchy_ok
from discordbot.permissions.reader import SnapshotReader, source_for
from discordbot.server_management import reconcile
from discordbot.server_management.checks import bot_ctx_from_bundle, raw_channel
from discordbot.server_management.constants import MANAGEABLE_OVERWRITE_MASK
from discordbot.server_management.reconcile import GuildSnap, Member

_VIEW = BIT[F.VIEW_CHANNEL]
_MANAGE_ROLES = BIT[F.MANAGE_ROLES]
_MANAGE_CHANNELS = BIT[F.MANAGE_CHANNELS]
CATEGORY_AUTHORITY = _VIEW | _MANAGE_CHANNELS | _MANAGE_ROLES
CHILD_AUTHORITY = _VIEW | _MANAGE_ROLES


class GuildReadError(Exception):
    def __init__(self, reason: str, retry_after: int | None = None) -> None:
        super().__init__(reason)
        self.reason: str = reason
        self.retry_after: int | None = retry_after


class _LiveReader(SnapshotReader):
    def _refresh_allowed(self, guild_id: str, refresh: bool) -> bool:
        return True


def _read_guild_snap(guild_id: str, refresh: bool, *, live: bool = False) -> GuildSnap:
    reader_type = _LiveReader if live else SnapshotReader
    reader = reader_type(source_for(guild_id))
    bundle = reader.guild_bundle(guild_id, refresh)
    if bundle.error is not None or bundle.guild is None:
        raise GuildReadError(bundle.error or "malformed_snapshot", bundle.retry_after)
    listed = reader._channels(guild_id, refresh)
    if listed.error:
        raise GuildReadError(listed.error, listed.retry_after)
    bot = bot_ctx_from_bundle(bundle, datetime.now(UTC))
    if bot is None:
        raise GuildReadError("malformed_snapshot")
    return GuildSnap(
        guild_id=guild_id,
        bot=bot,
        roles=list(bundle.guild.roles.values()),
        channels=[raw_channel(c) for c in listed.value.values()],
        owner_id=bundle.guild.owner_id,
    )


def read_guild_snap(guild_id: str, *, refresh: bool = False) -> GuildSnap:
    try:
        return _read_guild_snap(guild_id, refresh)
    except GuildReadError as exc:
        if not refresh or exc.reason != "network_error":
            raise
    return _read_guild_snap(guild_id, False)


def read_live_guild_snap(guild_id: str) -> GuildSnap:
    return _read_guild_snap(guild_id, True, live=True)


def _guild(snap: GuildSnap) -> perm.GuildSnap:
    return perm.GuildSnap(snap.guild_id, snap.owner_id, {r.id: r for r in snap.roles})


def _member(member: Member) -> perm.MemberSnap | None:
    try:
        user_id = str(member["user"]["id"])
        role_ids = tuple(str(r) for r in member.get("roles") or [])
        raw = member.get("communication_disabled_until")
        until = datetime.fromisoformat(raw) if raw else None
    except (KeyError, TypeError, ValueError):
        return None
    if until is not None and until.utcoffset() is None:
        return None
    return perm.MemberSnap(user_id, role_ids, until)


def _guild_effective(snap: GuildSnap, member: Member) -> Effective | None:
    actor = _member(member)
    if actor is None:
        return None
    effective = guild_permissions(_guild(snap), actor, datetime.now(UTC))
    return effective if effective.complete else None


def channel_by_id(snap: GuildSnap, channel_id: str) -> dict[str, Any] | None:
    return next((c for c in snap.channels if str(c["id"]) == channel_id), None)


def channel_authority(snap: GuildSnap, actor_member: Member, channel_id: str) -> int:
    effective = _guild_effective(snap, actor_member)
    if effective is None:
        return 0
    if effective.bypass:
        return MANAGEABLE_OVERWRITE_MASK
    channel = channel_by_id(snap, channel_id)
    actor = _member(actor_member)
    channel_snap = reconcile.snap_channel(channel) if channel else None
    if channel_snap is None or actor is None:
        return 0
    result = channel_permissions(
        _guild(snap), actor, channel_snap, None, datetime.now(UTC)
    )
    if not result.complete or not result.bits:
        return 0
    return result.bits & MANAGEABLE_OVERWRITE_MASK


def role_adopt_authority(
    guild_snapshot: GuildSnap, actor_member: Member, role_id: str
) -> bool:
    effective = _guild_effective(guild_snapshot, actor_member)
    if effective is None:
        return False
    if effective.bypass == "owner":
        return True
    if not (effective.bits or 0) & _MANAGE_ROLES:
        return False
    guild = _guild(guild_snapshot)
    actor = _member(actor_member)
    role = guild.roles.get(role_id)
    if actor is None or role is None:
        return False
    top = top_role(guild, actor)
    if top is None:
        return False
    return hierarchy_ok(top.position, top.id, role.position, role.id, False)


def category_authority(
    guild_snapshot: GuildSnap, actor_member: Member, category_id: str
) -> int:
    return channel_authority(guild_snapshot, actor_member, category_id)


def _private(channel: dict[str, Any], guild_id: str) -> bool:
    return any(
        str(o.get("id")) == guild_id and int(o.get("deny") or 0) & _VIEW
        for o in channel.get("permission_overwrites") or []
    )


def children_of(guild_snapshot: GuildSnap, category_id: str) -> list[dict[str, Any]]:
    return sorted(
        (
            c
            for c in guild_snapshot.channels
            if str(c.get("parent_id") or "") == category_id
        ),
        key=lambda c: int(c["id"]),
    )


def child_exclusions(
    guild_snapshot: GuildSnap, actor_member: Member, category_id: str
) -> list[str]:
    excluded: list[str] = []
    for child in children_of(guild_snapshot, category_id):
        child_id = str(child["id"])
        bits = channel_authority(guild_snapshot, actor_member, child_id)
        if _private(child, guild_snapshot.guild_id) or (
            bits & CHILD_AUTHORITY != CHILD_AUTHORITY
        ):
            excluded.append(child_id)
    return excluded


def role_denies_in(role_id: str, targets: list[dict[str, Any]]) -> list[str]:
    return [
        str(c["id"])
        for c in targets
        if any(
            str(o.get("id")) == role_id
            and int(o.get("type") or 0) == 0
            and int(o.get("deny") or 0)
            for o in c.get("permission_overwrites") or []
        )
    ]
