from dataclasses import dataclass
from datetime import datetime

from discordbot.permissions.actions import (
    MANAGEMENT_CHANNEL_ACTIONS,
    SERVER_MANAGEMENT_ACTIONS,
    profile_for,
)
from discordbot.permissions.effective import (
    THREAD_TYPES,
    VOICE_TYPES,
    channel_permissions,
    guild_permissions,
)
from discordbot.permissions.flags import BIT, labels
from discordbot.permissions.flags import PermissionFlag as F
from discordbot.permissions.schemas import (
    ActionKind,
    Blocker,
    ChannelSnap,
    Destination,
    GuildSnap,
    MemberSnap,
    Observation,
    PermissionCheckResult,
    ReasonCode,
    RoleSnap,
)
from discordbot.server_management.reconcile import hierarchy_ok


@dataclass(frozen=True)
class ResolvedCheck:
    key: str
    action: ActionKind
    destination: Destination
    channel: ChannelSnap | None
    parent: ChannelSnap | None
    role_ids: tuple[str, ...]
    include_rsvp: bool
    reference_present: bool | None
    message_owned: bool | None
    event_creator_is_bot: bool | None
    reason_override: ReasonCode | None
    extra_required: tuple[F, ...] = ()
    extra_blockers: tuple[Blocker, ...] = ()


@dataclass(frozen=True)
class SnapshotBundle:
    guild: GuildSnap | None
    member: MemberSnap | None
    observation: Observation | None
    error: ReasonCode | None
    retry_after: int | None


_EVENT_MODIFY = frozenset(
    {ActionKind.SCHEDULED_EVENT_UPDATE, ActionKind.SCHEDULED_EVENT_DELETE}
)
_EDIT = frozenset({ActionKind.SIGNUP_EDIT, ActionKind.ANNOUNCEMENT_EDIT})
_PING_ROLES = frozenset({ActionKind.SIGNUP_CREATE, ActionKind.ANNOUNCEMENT})
_UNCONFIGURED = frozenset(
    {"no_server_configured", "no_channel_configured", "pending_signup_post"}
)
_UNSUPPORTED = frozenset({"unsupported_channel_type", "unsupported_endpoint"})
_MANAGEMENT_CODES = frozenset(
    {
        "role_above_bot",
        "role_managed_by_integration",
        "role_has_permissions",
        "role_has_overwrites",
        "bot_cannot_edit_channel",
        "manage_permissions_requires_overwrite",
        "category_overwrites_exceed_bot",
    }
)


def top_role(guild: GuildSnap, member: MemberSnap) -> RoleSnap | None:
    roles = [guild.roles[r] for r in member.role_ids if r in guild.roles]
    return max(roles, key=lambda r: (r.position, -int(r.id)), default=None)


def _role_blockers(
    guild: GuildSnap, member: MemberSnap, role_ids: tuple[str, ...]
) -> list[Blocker]:
    owner = member.user_id == guild.owner_id
    top = top_role(guild, member)
    blockers: list[Blocker] = []
    for role_id in dict.fromkeys(role_ids):
        role = guild.roles.get(role_id)
        if role is None:
            blockers.append(Blocker(code="role_missing", role_id=role_id))
            continue
        if role.managed:
            blockers.append(
                Blocker(
                    code="role_managed_by_integration",
                    role_id=role_id,
                    role_name=role.name,
                )
            )
        if role.permissions:
            blockers.append(
                Blocker(
                    code="role_has_permissions",
                    role_id=role_id,
                    role_name=role.name,
                    missing=labels(role.permissions),
                )
            )
        if not hierarchy_ok(
            top.position if top else 0,
            top.id if top else None,
            role.position,
            role.id,
            owner,
        ):
            blockers.append(
                Blocker(
                    code="role_above_bot",
                    role_id=role_id,
                    role_name=role.name,
                    bot_role_name=top.name if top else None,
                )
            )
    return blockers


def _explicit_manage_roles(channel: ChannelSnap, member: MemberSnap) -> bool:
    return any(
        overwrite.allow & BIT[F.MANAGE_ROLES]
        and (
            (overwrite.type == 0 and overwrite.id in member.role_ids)
            or (overwrite.type == 1 and overwrite.id == member.user_id)
        )
        for overwrite in channel.overwrites
    )


def _channel_blockers(
    check: ResolvedCheck, member: MemberSnap, channel: ChannelSnap, current: int
) -> list[Blocker]:
    needed = [F.VIEW_CHANNEL, F.MANAGE_ROLES]
    if channel.type in VOICE_TYPES:
        needed.append(F.CONNECT)
    lacking = [flag.value for flag in needed if not current & BIT[flag]]
    if lacking:
        return [Blocker(code="bot_cannot_edit_channel", missing=lacking)]
    if F.MANAGE_ROLES in check.extra_required and not _explicit_manage_roles(
        channel, member
    ):
        return [
            Blocker(
                code="manage_permissions_requires_overwrite",
                missing=[F.MANAGE_ROLES.value],
            )
        ]
    return []


def _merge_blockers(blockers: list[Blocker], extra: tuple[Blocker, ...]) -> None:
    for blocker in extra:
        same = next(
            (
                b
                for b in blockers
                if b.code == blocker.code and b.role_id == blocker.role_id
            ),
            None,
        )
        if same is None:
            blockers.append(blocker.model_copy(deep=True))
            continue
        same.channels = list(dict.fromkeys([*same.channels, *blocker.channels]))
        same.missing = list(dict.fromkeys([*same.missing, *blocker.missing]))
        same.detail = same.detail or blocker.detail


def evaluate(
    check: ResolvedCheck, bundle: SnapshotBundle, now: datetime
) -> PermissionCheckResult:
    channel = check.channel
    in_thread = channel is not None and channel.type in THREAD_TYPES
    profile = profile_for(
        check.action,
        in_thread=in_thread,
        include_rsvp=check.include_rsvp,
        own_event=check.event_creator_is_bot,
        extra_required=check.extra_required,
    )
    result = PermissionCheckResult(
        key=check.key,
        action=check.action,
        status="unknown",
        destination=check.destination,
        required_all=[flag.value for flag in profile.required_all],
        required_any=[[flag.value for flag in group] for group in profile.required_any],
        retry_after_seconds=bundle.retry_after,
    )
    if profile.scope == "recipient":
        result.destination = Destination(kind="dm", source="recipient")
        result.status = "not_applicable"
        return result
    if profile.scope == "unsupported":
        result.status, result.reason = "unsupported", "unsupported_endpoint"
        return result
    if profile.scope == "guild":
        result.destination = Destination(kind="guild", source="guild")
    reason = check.reason_override or bundle.error
    if reason is not None:
        result.reason = reason
        result.status = (
            "unconfigured"
            if reason in _UNCONFIGURED
            else "unsupported"
            if reason in _UNSUPPORTED
            else "unknown"
        )
        return result
    if bundle.guild is None:
        result.status, result.reason = "unconfigured", "no_server_configured"
        return result
    if check.action in _EVENT_MODIFY and check.reference_present is not True:
        result.status = "unconfigured"
        result.blockers.append(Blocker(code="missing_reference"))
        return result
    if check.action == ActionKind.START_MENTION and check.reference_present is not True:
        result.status, result.reason = "unconfigured", "pending_signup_post"
        return result
    if check.action in _EDIT and check.reference_present is not True:
        result.status = "unconfigured"
        result.blockers.append(Blocker(code="missing_reference"))
        return result
    if profile.scope == "channel":
        if channel is None:
            if check.destination.channel_id is None:
                result.status, result.reason = "unconfigured", "no_channel_configured"
            else:
                result.reason = "resource_unavailable"
            return result
        if channel.type not in profile.channel_types:
            result.status = "unsupported"
            result.reason = "unsupported_channel_type"
            return result
        if channel.id != check.destination.channel_id:
            result.reason = "malformed_snapshot"
            return result
    observation = bundle.observation
    if (
        observation is None
        or observation.observed_at.tzinfo is None
        or observation.expires_at.tzinfo is None
        or not observation.observed_at <= now < observation.expires_at
    ):
        result.reason = "malformed_snapshot"
        return result
    result.checked_at, result.expires_at = (
        observation.observed_at,
        observation.expires_at,
    )
    if bundle.member is None:
        result.reason = "bot_unavailable"
        return result
    effective = (
        channel_permissions(bundle.guild, bundle.member, channel, check.parent, now)
        if profile.scope == "channel" and channel is not None
        else guild_permissions(bundle.guild, bundle.member, now)
    )
    if not effective.complete or effective.bits is None or effective.base_bits is None:
        result.reason = "malformed_snapshot"
        return result
    current = effective.bits
    result.granted = labels(current)
    result.effective_permissions = str(current)
    result.raw_permissions = str(effective.base_bits)
    result.base_granted = labels(effective.base_bits)
    result.bypass = effective.bypass
    if check.action in _PING_ROLES:
        for role_id in dict.fromkeys(check.role_ids):
            role = bundle.guild.roles.get(role_id)
            if role is None:
                result.blockers.append(Blocker(code="role_missing", role_id=role_id))
            elif not role.mentionable:
                if F.MENTION_EVERYONE.value not in result.required_all:
                    result.required_all.append(F.MENTION_EVERYONE.value)
                if not current & BIT[F.MENTION_EVERYONE]:
                    result.blockers.append(
                        Blocker(
                            code="role_not_mentionable",
                            role_id=role_id,
                            missing=[F.MENTION_EVERYONE.value],
                        )
                    )
    if check.action in SERVER_MANAGEMENT_ACTIONS:
        if check.role_ids:
            result.blockers.extend(
                _role_blockers(bundle.guild, bundle.member, check.role_ids)
            )
        if (
            check.action in MANAGEMENT_CHANNEL_ACTIONS
            and channel is not None
            and effective.bypass is None
        ):
            result.blockers.extend(
                _channel_blockers(check, bundle.member, channel, current)
            )
        _merge_blockers(result.blockers, check.extra_blockers)
    result.missing = [
        flag for flag in result.required_all if not current & BIT[F(flag)]
    ]
    unmet_alternatives = [
        group
        for group in result.required_any
        if not any(current & BIT[F(flag)] for flag in group)
    ]
    if effective.timeout_until is not None:
        result.expires_at = min(result.expires_at, effective.timeout_until)
        stripped = [
            flag for flag in result.missing if effective.base_bits & BIT[F(flag)]
        ]
        for group in unmet_alternatives:
            if any(effective.base_bits & BIT[F(flag)] for flag in group):
                stripped.extend(group)
        if stripped:
            result.blockers.append(
                Blocker(
                    code="communication_timeout", missing=list(dict.fromkeys(stripped))
                )
            )
    if channel is not None and profile.scope == "channel":
        if (
            check.action == ActionKind.SIGNUP_CREATE
            and channel.type == 15
            and channel.available_tags_required
        ):
            result.blockers.append(Blocker(code="forum_requires_tag"))
        if in_thread:
            meta = channel.thread_meta
            if meta is None or meta.private != (channel.type == 12):
                result.reason = "malformed_snapshot"
            else:
                if meta.private and meta.bot_is_member is not True:
                    result.blockers.append(Blocker(code="private_thread_access"))
                if meta.archived:
                    result.blockers.append(Blocker(code="thread_archived"))
                if meta.locked:
                    result.blockers.append(Blocker(code="thread_locked"))
    ownership_unknown = (
        check.action in _EDIT
        and check.message_owned is not True
        or check.action in _EVENT_MODIFY
        and check.event_creator_is_bot is None
        and not current & BIT[F.MANAGE_EVENTS]
    )
    if ownership_unknown:
        result.reason = "malformed_snapshot"
    codes = {blocker.code for blocker in result.blockers}
    if "forum_requires_tag" in codes:
        result.status = "unsupported"
    elif result.reason is not None:
        result.status = "unknown"
    elif codes & _MANAGEMENT_CODES or (
        codes and check.action in SERVER_MANAGEMENT_ACTIONS
    ):
        result.status = "missing_permissions"
    elif codes & {
        "role_missing",
        "private_thread_access",
        "thread_archived",
        "thread_locked",
    }:
        result.status = "unknown"
    elif result.missing or unmet_alternatives:
        result.status = "missing_permissions"
    else:
        result.status = "verified"
    return result
