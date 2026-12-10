from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from django.utils import timezone

from discordbot.models_server_management import (
    DiscordManagedCategory,
    DiscordServerManagement,
)
from discordbot.permissions.effective import VOICE_TYPES, guild_permissions
from discordbot.permissions.evaluate import (
    ResolvedCheck,
    SnapshotBundle,
    evaluate,
    top_role,
)
from discordbot.permissions.flags import BIT, labels
from discordbot.permissions.flags import PermissionFlag as F
from discordbot.permissions.reader import SnapshotReader, source_for
from discordbot.permissions.schemas import (
    ActionKind,
    Blocker,
    ChannelSnap,
    Destination,
    PermissionChecksResponse,
    ResolvedCheckInput,
)
from discordbot.permissions.service import run_checks
from discordbot.server_management import reconcile
from discordbot.server_management.constants import (
    CATEGORY_CAP,
    MANAGEABLE_OVERWRITE_MASK,
    names_to_mask,
)
from discordbot.server_management.schemas import ManagementDraft
from org.models import Organization

CHILD_CHECK_LIMIT = 20
OUTSIDE_CHANNEL_LIMIT = 5
MAX_MANAGEMENT_CHECKS = 3 + 2 * CATEGORY_CAP + CHILD_CHECK_LIMIT
_MANAGE_ROLES = BIT[F.MANAGE_ROLES]
_AGGREGATED = (reconcile.CANNOT_EDIT, reconcile.REQUIRES_OVERWRITE)

ConflictCode = Literal["unverified_guild", "stale_config"]


class ManagementConflict(Exception):
    def __init__(self, code: ConflictCode) -> None:
        super().__init__(code)
        self.code: ConflictCode = code


class DraftError(ValueError):
    def __init__(self, code: Literal["unknown_id", "invalid_permissions"]) -> None:
        super().__init__(code)
        self.code: Literal["unknown_id", "invalid_permissions"] = code


@dataclass(frozen=True)
class GuildSnapshot:
    bundle: SnapshotBundle
    channels: dict[str, ChannelSnap] | None


@dataclass(frozen=True)
class _Category:
    channel_id: str
    authorized_mask: int
    excluded: frozenset[str]
    lobby_channel_id: str | None


def require_fresh_guild(
    management: DiscordServerManagement | None, org: Organization
) -> str:
    if management is None or not management.guild_id or not management.verified_at:
        raise ManagementConflict("unverified_guild")
    if management.guild_id != org.discord_server_id:
        raise ManagementConflict("stale_config")
    return management.guild_id


def _flags(mask: int) -> tuple[F, ...]:
    return tuple(flag for flag in F if mask & BIT[flag])


def raw_channel(channel: ChannelSnap) -> dict[str, Any]:
    return {
        "id": channel.id,
        "guild_id": channel.guild_id,
        "type": channel.type,
        "name": channel.name,
        "parent_id": channel.parent_id,
        "permission_overwrites": [
            {
                "id": o.id,
                "type": o.type,
                "allow": str(o.allow),
                "deny": str(o.deny),
            }
            for o in channel.overwrites
        ],
    }


def bot_ctx_from_bundle(
    bundle: SnapshotBundle, now: datetime
) -> reconcile.BotCtx | None:
    guild, member = bundle.guild, bundle.member
    if guild is None or member is None:
        return None
    effective = guild_permissions(guild, member, now)
    if not effective.complete:
        return None
    top = top_role(guild, member)
    return reconcile.BotCtx(
        bot_id=member.user_id,
        is_owner=member.user_id == guild.owner_id,
        is_admin=effective.bypass == "administrator",
        top_position=top.position if top else 0,
        top_role_id=top.id if top else None,
        guild_bits=effective.bits or 0,
        roles=list(guild.roles.values()),
        member_role_ids=list(member.role_ids),
    )


def inherit_ok(
    bot_ctx: reconcile.BotCtx, category: dict[str, Any]
) -> list[tuple[str, int]]:
    if bot_ctx.is_owner or bot_ctx.is_admin:
        return []
    found: list[tuple[str, int]] = []
    for overwrite in category.get("permission_overwrites") or []:
        bits = int(overwrite.get("allow") or 0) | int(overwrite.get("deny") or 0)
        bad = bits & ~bot_ctx.guild_bits
        if bits & _MANAGE_ROLES and not reconcile._explicit_manage_roles(
            bot_ctx, category
        ):
            bad |= _MANAGE_ROLES
        if bad:
            found.append((str(overwrite.get("id")), bad))
    return found


def _stored_categories(management: DiscordServerManagement) -> list[_Category]:
    return [
        _Category(
            channel_id=row.channel_id,
            authorized_mask=int(row.authorized_mask),
            excluded=frozenset(str(c) for c in row.excluded_channel_ids or []),
            lobby_channel_id=row.lobby_channel_id,
        )
        for row in management.categories.filter(
            state=DiscordManagedCategory.State.ACTIVE
        ).order_by("pk")
    ]


def _mask(names: list[F] | None, stored: int) -> int:
    if names is None:
        return stored
    try:
        return names_to_mask(names)
    except ValueError:
        raise DraftError("invalid_permissions") from None


def _validate(draft: ManagementDraft, snapshot: GuildSnapshot | None) -> None:
    if snapshot is None:
        return
    guild = snapshot.bundle.guild
    if guild is not None:
        for role_id in (draft.admin_role_id, draft.staff_role_id):
            if role_id is not None and (
                role_id not in guild.roles or role_id == guild.id
            ):
                raise DraftError("unknown_id")
    if snapshot.channels is not None:
        for channel_id in draft.category_ids or []:
            channel = snapshot.channels.get(channel_id)
            if channel is None or channel.type != 4:
                raise DraftError("unknown_id")


def _child_failures(
    category: _Category,
    extra: tuple[F, ...],
    snapshot: GuildSnapshot,
    now: datetime,
) -> list[tuple[ChannelSnap, list[str]]]:
    channels = snapshot.channels or {}
    children = sorted(
        (
            c
            for c in channels.values()
            if c.parent_id == category.channel_id
            and c.type in VOICE_TYPES
            and c.id not in category.excluded
            and c.id != category.lobby_channel_id
        ),
        key=lambda c: int(c.id),
    )
    failures: list[tuple[ChannelSnap, list[str]]] = []
    for child in children:
        result = evaluate(
            ResolvedCheck(
                key="child",
                action=ActionKind.VOICE_CHANNEL_MANAGE,
                destination=Destination(
                    kind="channel", channel_id=child.id, source="configured"
                ),
                channel=child,
                parent=None,
                role_ids=(),
                include_rsvp=False,
                reference_present=None,
                message_owned=None,
                event_creator_is_bot=None,
                reason_override=None,
                extra_required=extra,
            ),
            snapshot.bundle,
            now,
        )
        if result.status != "verified":
            failures.append((child, [b.code for b in result.blockers]))
    return failures


def _category_blockers(
    category: _Category,
    failures: list[tuple[ChannelSnap, list[str]]],
    bot_ctx: reconcile.BotCtx | None,
    snapshot: GuildSnapshot,
) -> list[Blocker]:
    blockers: list[Blocker] = []
    channels = snapshot.channels or {}
    guild = snapshot.bundle.guild
    head = channels.get(category.channel_id)
    if bot_ctx is not None and head is not None:
        for overwrite_id, bits in inherit_ok(bot_ctx, raw_channel(head)):
            role = guild.roles.get(overwrite_id) if guild else None
            blockers.append(
                Blocker(
                    code="category_overwrites_exceed_bot",
                    role_id=overwrite_id,
                    role_name=role.name if role else None,
                    missing=labels(bits),
                )
            )
    for code in _AGGREGATED:
        names = [child.name for child, codes in failures if code in codes]
        if names:
            blockers.append(
                Blocker(
                    code=code,
                    channels=names[:CHILD_CHECK_LIMIT],
                    detail=f"{len(names)} channels",
                )
            )
    return blockers


def _outside_blockers(
    role_ids: list[str],
    categories: list[_Category],
    snapshot: GuildSnapshot | None,
) -> list[Blocker]:
    if snapshot is None or snapshot.channels is None or not role_ids:
        return []
    raws = [raw_channel(c) for c in snapshot.channels.values()]
    managed = reconcile.managed_target_ids(
        [
            reconcile.CategoryPlan(
                c.channel_id,
                "active",
                c.authorized_mask,
                c.excluded,
                c.lobby_channel_id,
            )
            for c in categories
        ],
        raws,
    )
    guild = snapshot.bundle.guild
    blockers: list[Blocker] = []
    for role_id in role_ids:
        outside = reconcile.outside_overwrites(role_id, raws, managed)
        if not outside:
            continue
        role = guild.roles.get(role_id) if guild else None
        blockers.append(
            Blocker(
                code="role_has_overwrites",
                role_id=role_id,
                role_name=role.name if role else None,
                channels=[
                    snapshot.channels[c].name for c in outside[:OUTSIDE_CHANNEL_LIMIT]
                ],
                detail=f"{len(outside)} channels",
            )
        )
    return blockers


def build_management_descriptors(
    management: DiscordServerManagement,
    draft: ManagementDraft | None,
    *,
    snapshot: GuildSnapshot | None = None,
    now: datetime | None = None,
) -> list[ResolvedCheckInput]:
    now = now or timezone.now()
    if draft is not None:
        _validate(draft, snapshot)
    admin_role = (draft and draft.admin_role_id) or management.admin_role_id
    staff_role = (draft and draft.staff_role_id) or management.staff_role_id
    admin_allow = _mask(draft and draft.admin_permissions, management.admin_allow())
    staff_allow = _mask(draft and draft.staff_permissions, management.staff_allow())
    categories = _stored_categories(management)
    if draft is not None and draft.category_ids is not None:
        stored = {c.channel_id: c for c in categories}
        categories = [
            stored.get(
                cid, _Category(cid, MANAGEABLE_OVERWRITE_MASK, frozenset(), None)
            )
            for cid in dict.fromkeys(draft.category_ids)
        ]
    adopted = [
        r
        for r, saved in (
            (admin_role, management.admin_role_id),
            (staff_role, management.staff_role_id),
        )
        if r and r != saved
    ]
    checks = [
        ResolvedCheckInput(
            key="server-manage-roles",
            action=ActionKind.SERVER_MANAGE_ROLES,
            destination_source="guild",
            channel_id=None,
            role_ids=tuple(r for r in dict.fromkeys((admin_role, staff_role)) if r),
            extra_blockers=tuple(_outside_blockers(adopted, categories, snapshot)),
        ),
        ResolvedCheckInput(
            key="server-manage-channels",
            action=ActionKind.SERVER_MANAGE_CHANNELS,
            destination_source="guild",
            channel_id=None,
        ),
        ResolvedCheckInput(
            key="server-move-members",
            action=ActionKind.SERVER_MOVE_MEMBERS,
            destination_source="guild",
            channel_id=None,
        ),
    ]
    usable = (
        snapshot is not None
        and snapshot.channels is not None
        and snapshot.bundle.error is None
        and snapshot.bundle.guild is not None
        and snapshot.bundle.member is not None
    )
    bot_ctx = bot_ctx_from_bundle(snapshot.bundle, now) if usable and snapshot else None
    children: list[ResolvedCheckInput] = []
    for category in categories:
        extra = _flags((admin_allow | staff_allow) & category.authorized_mask)
        failures = (
            _child_failures(category, extra, snapshot, now)
            if usable and snapshot
            else []
        )
        checks.append(
            ResolvedCheckInput(
                key=f"category-{category.channel_id}",
                action=ActionKind.CATEGORY_MANAGE,
                destination_source="configured",
                channel_id=category.channel_id,
                extra_required=extra,
                extra_blockers=tuple(
                    _category_blockers(category, failures, bot_ctx, snapshot)
                    if snapshot
                    else ()
                ),
            )
        )
        if category.lobby_channel_id:
            checks.append(
                ResolvedCheckInput(
                    key=f"lobby-{category.lobby_channel_id}",
                    action=ActionKind.VOICE_CHANNEL_MANAGE,
                    destination_source="configured",
                    channel_id=category.lobby_channel_id,
                    extra_required=extra,
                )
            )
        children.extend(
            ResolvedCheckInput(
                key=f"channel-{child.id}",
                action=ActionKind.VOICE_CHANNEL_MANAGE,
                destination_source="configured",
                channel_id=child.id,
                extra_required=extra,
            )
            for child, _ in failures
        )
    return checks + children[:CHILD_CHECK_LIMIT]


def management_checks(
    management: DiscordServerManagement | None,
    org: Organization,
    draft: ManagementDraft | None,
    *,
    refresh: bool,
) -> PermissionChecksResponse:
    guild_id = require_fresh_guild(management, org)
    if management is None:
        raise ManagementConflict("unverified_guild")
    reader = SnapshotReader(source_for(guild_id))
    bundle = reader.guild_bundle(guild_id, refresh)
    channels = None
    if bundle.error is None:
        listed = reader._channels(guild_id, refresh)
        channels = None if listed.error else listed.value
    checks = build_management_descriptors(
        management, draft, snapshot=GuildSnapshot(bundle, channels)
    )
    return run_checks(
        guild_id,
        checks,
        refresh=refresh,
        reader=reader,
        max_checks=MAX_MANAGEMENT_CHECKS,
    )
