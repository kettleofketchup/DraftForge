"""Pure reconcile planners for DF-managed roles and category overwrites.

No Django, no models, no I/O: inputs are raw Discord objects and snapshots.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from discordbot.permissions import schemas as perm
from discordbot.permissions.effective import (
    VOICE_TYPES,
    channel_permissions,
    guild_permissions,
)
from discordbot.permissions.flags import BIT, PermissionFlag
from discordbot.permissions.schemas import RoleSnap

type Channel = dict[str, Any]
type Member = dict[str, Any]

CHANNEL_NAME_MAX = 100
FALLBACK_CHANNEL_NAME = "Team"

_VIEW = BIT[PermissionFlag.VIEW_CHANNEL]
_CONNECT = BIT[PermissionFlag.CONNECT]
_MANAGE_ROLES = BIT[PermissionFlag.MANAGE_ROLES]

CANNOT_EDIT = "bot_cannot_edit_channel"
REQUIRES_OVERWRITE = "manage_permissions_requires_overwrite"


@dataclass(frozen=True)
class BotCtx:
    bot_id: str
    is_owner: bool
    is_admin: bool
    top_position: int
    top_role_id: str | None
    guild_bits: int
    roles: list[RoleSnap]
    member_role_ids: list[str]


@dataclass(frozen=True)
class CategoryPlan:
    channel_id: str
    state: Literal["active", "removing"]
    authorized_mask: int
    excluded_channel_ids: frozenset[str]
    lobby_channel_id: str | None


@dataclass(frozen=True)
class RoleDiff:
    add: list[tuple[str, str]]
    remove: list[tuple[str, str]]
    skipped_not_in_guild: set[str]


@dataclass(frozen=True)
class WriteCheck:
    ok: bool
    write_allow: int
    missing: int
    blockers: list[str]


@dataclass(frozen=True)
class OverwriteWrite:
    channel_id: str
    role_id: str
    allow: int
    deny: int


@dataclass(frozen=True)
class GuildSnap:
    guild_id: str
    bot: BotCtx
    roles: list[RoleSnap]
    channels: list[Channel]
    owner_id: str


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _overwrites(channel: Channel) -> list[dict[str, Any]]:
    return channel.get("permission_overwrites") or []


def _role_overwrite(channel: Channel, role_id: str) -> tuple[int, int] | None:
    for overwrite in _overwrites(channel):
        if str(overwrite.get("id")) == role_id and _int(overwrite.get("type")) == 0:
            return _int(overwrite.get("allow")), _int(overwrite.get("deny"))
    return None


def has_role_overwrite(channel: Channel, role_id: str) -> bool:
    return _role_overwrite(channel, role_id) is not None


def snap_channel(channel: Channel) -> perm.ChannelSnap | None:
    try:
        overwrites = tuple(
            perm.Overwrite(
                str(o["id"]), int(o["type"]), int(o["allow"]), int(o["deny"])
            )
            for o in _overwrites(channel)
        )
        return perm.ChannelSnap(
            id=str(channel["id"]),
            guild_id=str(channel["guild_id"]),
            type=int(channel["type"]),
            name=str(channel.get("name") or ""),
            parent_id=str(channel["parent_id"]) if channel.get("parent_id") else None,
            overwrites=overwrites,
            flags=_int(channel.get("flags")),
            thread_meta=None,
            available_tags_required=False,
        )
    except (KeyError, TypeError, ValueError):
        return None


def bot_channel_bits(bot_ctx: BotCtx, channel: Channel) -> int:
    snap = snap_channel(channel)
    if snap is None:
        return 0
    guild = perm.GuildSnap(
        id=snap.guild_id,
        owner_id=bot_ctx.bot_id if bot_ctx.is_owner else "",
        roles={role.id: role for role in bot_ctx.roles},
    )
    member = perm.MemberSnap(bot_ctx.bot_id, tuple(bot_ctx.member_role_ids), None)
    effective = channel_permissions(guild, member, snap, None, datetime.now(UTC))
    return effective.bits if effective.complete and effective.bits else 0


def _explicit_manage_roles(bot_ctx: BotCtx, channel: Channel) -> bool:
    for overwrite in _overwrites(channel):
        kind = _int(overwrite.get("type"))
        target = str(overwrite.get("id"))
        ours = (kind == 0 and target in bot_ctx.member_role_ids) or (
            kind == 1 and target == bot_ctx.bot_id
        )
        if ours and _int(overwrite.get("allow")) & _MANAGE_ROLES:
            return True
    return False


def bot_can_write(bot_ctx: BotCtx, channel: Channel, allow: int) -> WriteCheck:
    if bot_ctx.is_owner or bot_ctx.is_admin:
        return WriteCheck(True, allow, 0, [])
    held = bot_channel_bits(bot_ctx, channel)
    needed = _VIEW | _MANAGE_ROLES
    if _int(channel.get("type")) in VOICE_TYPES:
        needed |= _CONNECT
    if held & needed != needed:
        return WriteCheck(False, 0, allow, [CANNOT_EDIT])
    if _explicit_manage_roles(bot_ctx, channel) or not allow & _MANAGE_ROLES:
        missing = allow & ~held
        return WriteCheck(not missing, allow & held, missing, [])
    rest = allow & ~_MANAGE_ROLES
    missing = (rest & ~held) | _MANAGE_ROLES
    return WriteCheck(False, rest & held, missing, [REQUIRES_OVERWRITE])


def _children(category_id: str, channels: list[Channel]) -> list[Channel]:
    return sorted(
        (c for c in channels if str(c.get("parent_id") or "") == category_id),
        key=lambda c: (_int(c.get("position")), str(c["id"])),
    )


def _targets(category: CategoryPlan, channels: list[Channel]) -> list[Channel]:
    head = [c for c in channels if str(c["id"]) == category.channel_id]
    return head + [
        c
        for c in _children(category.channel_id, channels)
        if str(c["id"]) not in category.excluded_channel_ids
    ]


def managed_target_ids(
    categories: list[CategoryPlan], channels: list[Channel]
) -> set[str]:
    return {
        str(c["id"])
        for category in categories
        if category.state == "active"
        for c in _targets(category, channels)
    }


def plan_role_sync(
    desired_admin: set[str],
    desired_staff: set[str],
    guild_members: list[Member],
    admin_role_id: str | None,
    staff_role_id: str | None,
    *,
    can_add_admin: bool,
    can_add_staff: bool,
) -> RoleDiff:
    present: dict[str, set[str]] = {
        str(m["user"]["id"]): {str(r) for r in m.get("roles") or []}
        for m in guild_members
        if isinstance(m.get("user"), dict) and m["user"].get("id")
    }
    staff_only = desired_staff - desired_admin
    add: list[tuple[str, str]] = []
    remove: list[tuple[str, str]] = []
    for desired, role_id, can_add in (
        (desired_admin, admin_role_id, can_add_admin),
        (staff_only, staff_role_id, can_add_staff),
    ):
        if not role_id:
            continue
        if can_add:
            add.extend(
                (u, role_id)
                for u in sorted(desired)
                if u in present and role_id not in present[u]
            )
        remove.extend(
            (u, role_id)
            for u in sorted(present)
            if role_id in present[u] and u not in desired
        )
    skipped = (desired_admin | desired_staff) - present.keys()
    return RoleDiff(add, remove, skipped)


def plan_overwrites(
    bot_ctx: BotCtx,
    categories: list[CategoryPlan],
    channels_by_id: dict[str, Channel],
    role_bits: dict[str, int],
) -> tuple[list[OverwriteWrite], list[dict[str, Any]]]:
    channels = list(channels_by_id.values())
    writes: list[OverwriteWrite] = []
    issues: list[dict[str, Any]] = []
    for category in categories:
        if category.state != "active":
            continue
        if category.channel_id not in channels_by_id:
            issues.append(
                {"code": "category_missing", "channel_id": category.channel_id}
            )
            continue
        for role_id, bits in role_bits.items():
            if cut := bits & ~category.authorized_mask:
                issues.append(
                    {
                        "code": "bits_not_authorized",
                        "channel_id": category.channel_id,
                        "role_id": role_id,
                        "bits": cut,
                    }
                )
        for target in _targets(category, channels):
            target_id = str(target["id"])
            for role_id, bits in role_bits.items():
                check = bot_can_write(bot_ctx, target, bits & category.authorized_mask)
                for blocker in check.blockers:
                    issues.append(
                        {
                            "code": blocker,
                            "channel_id": target_id,
                            "role_id": role_id,
                            "missing": check.missing,
                        }
                    )
                if CANNOT_EDIT in check.blockers:
                    continue
                lacking = check.missing
                if REQUIRES_OVERWRITE in check.blockers:
                    lacking &= ~_MANAGE_ROLES
                if lacking:
                    issues.append(
                        {
                            "code": "bot_lacks_bits",
                            "channel_id": target_id,
                            "role_id": role_id,
                            "missing": lacking,
                        }
                    )
                current = _role_overwrite(target, role_id)
                desired = (check.write_allow, 0)
                if current == desired or (current is None and not check.write_allow):
                    continue
                writes.append(OverwriteWrite(target_id, role_id, *desired))
    return writes, issues


def plan_stray_overwrites(
    channels: list[Channel],
    managed_target_ids: set[str],
    excluded_ids: set[str],
    role_ids: set[str],
) -> list[tuple[str, str]]:
    strays: list[tuple[str, str]] = []
    for channel in channels:
        channel_id = str(channel["id"])
        if channel_id in managed_target_ids or channel_id in excluded_ids:
            continue
        strays.extend(
            (channel_id, str(o["id"]))
            for o in _overwrites(channel)
            if _int(o.get("type")) == 0 and str(o.get("id")) in role_ids
        )
    return strays


def authorized_voice_channel(
    channel: Channel | None,
    guild_id: str,
    managed: set[str],
    excluded: set[str],
    expected_parent: str | None = None,
) -> bool:
    if channel is None:
        return False
    parent = str(channel.get("parent_id") or "")
    return (
        _int(channel.get("type")) in VOICE_TYPES
        and str(channel.get("guild_id") or guild_id) == guild_id
        and str(channel["id"]) not in excluded
        and parent in managed
        and (expected_parent is None or parent == expected_parent)
    )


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


def build_bot_ctx(
    guild: dict[str, Any], bot_member: dict[str, Any], now: datetime
) -> BotCtx | None:
    try:
        owner_id = str(guild.get("owner_id") or "")
        roles = {
            str(r["id"]): RoleSnap(
                str(r["id"]),
                int(r.get("permissions") or 0),
                bool(r.get("mentionable")),
                bool(r.get("managed")),
                int(r.get("position") or 0),
                str(r.get("name") or ""),
            )
            for r in guild["roles"]
        }
        guild_snap = perm.GuildSnap(str(guild["id"]), owner_id, roles)
        bot_id = str(bot_member["user"]["id"])
        role_ids = tuple(str(r) for r in bot_member.get("roles") or [])
    except (KeyError, TypeError, ValueError):
        return None
    effective = guild_permissions(
        guild_snap, perm.MemberSnap(bot_id, role_ids, None), now
    )
    if not effective.complete:
        return None
    top = max(
        (roles[r] for r in role_ids if r in roles),
        key=lambda r: (r.position, -int(r.id)),
        default=None,
    )
    return BotCtx(
        bot_id=bot_id,
        is_owner=bot_id == owner_id,
        is_admin=effective.bypass == "administrator",
        top_position=top.position if top else 0,
        top_role_id=top.id if top else None,
        guild_bits=effective.bits or 0,
        roles=list(roles.values()),
        member_role_ids=list(role_ids),
    )


def role_add_blockers(bot_ctx: BotCtx, role_id: str) -> list[str]:
    role = next((r for r in bot_ctx.roles if r.id == role_id), None)
    if role is None:
        return ["role_missing"]
    blockers: list[str] = []
    if role.managed:
        blockers.append("role_managed_by_integration")
    if role.permissions:
        blockers.append("role_has_permissions")
    if not hierarchy_ok(
        bot_ctx.top_position,
        bot_ctx.top_role_id,
        role.position,
        role.id,
        bot_ctx.is_owner,
    ):
        blockers.append("role_above_bot")
    return blockers


def hierarchy_ok(
    bot_top_position: int,
    bot_top_id: str | None,
    role_position: int,
    role_id: str,
    is_owner: bool,
) -> bool:
    if is_owner:
        return True
    if bot_top_id is None or bot_top_id == role_id:
        return False
    if bot_top_position != role_position:
        return bot_top_position > role_position
    return int(bot_top_id) < int(role_id)


def outside_overwrites(
    role_id: str, channels: list[Channel], managed_ids: set[str]
) -> list[str]:
    return [
        str(c["id"])
        for c in channels
        if str(c["id"]) not in managed_ids
        and (current := _role_overwrite(c, role_id)) is not None
        and current[0]
    ]


def role_denies_in(role_id: str, targets: list[Channel]) -> list[str]:
    return [
        str(c["id"])
        for c in targets
        if (current := _role_overwrite(c, role_id)) is not None and current[1]
    ]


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
