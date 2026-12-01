import math
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from uuid import uuid4

from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone
from pydantic import BaseModel, ValidationError
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from social_django.models import UserSocialAuth

from app.models import CustomUser
from discordbot.models_server_management import (
    DiscordManagedCategory,
    DiscordRoleRevocation,
    DiscordServerManagement,
)
from discordbot.permissions.effective import VOICE_TYPES
from discordbot.permissions.flags import PermissionFlag as Flag
from discordbot.permissions.hierarchy import hierarchy_ok
from discordbot.server_management import discord_api, lifecycle, reconcile
from discordbot.server_management.authority import (
    CATEGORY_AUTHORITY,
    CHILD_AUTHORITY,
    GuildReadError,
    category_authority,
    channel_authority,
    channel_by_id,
    child_exclusions,
    children_of,
    is_private,
    read_guild_snap,
    read_live_guild_snap,
    role_adopt_authority,
    role_denies_in,
)
from discordbot.server_management.checks import (
    ManagementConflict,
    require_fresh_guild,
)
from discordbot.server_management.constants import (
    CATEGORY_CAP,
    LEASE_TTL_S,
    MANAGEABLE_OVERWRITE_MASK,
    SERVER_MANAGEMENT_BITS,
    mask_to_names,
    names_to_mask,
    org_lease_key,
)
from discordbot.server_management.discord_api import DiscordWriteError, Err
from discordbot.server_management.hooks import (
    enqueue_management_sync,
    enqueue_on_commit,
)
from discordbot.server_management.plan import OPEN_REVOCATION_STATES, roster_preview
from discordbot.server_management.reconcile import GuildSnap, Member
from discordbot.server_management.schemas import (
    AddCategoryRequest,
    ChannelRef,
    ConfirmRequired,
    IncludeChannelRequest,
    ManagedCategoryConfig,
    RoleMembersPreview,
    RoleSlotConfig,
    ServerManagementConfig,
    ServerManagementError,
    ServerManagementErrorCode,
    ServerManagementPatch,
    SetRoleRequest,
    SetupChecklist,
    SetupItem,
    Slot,
    SyncQueued,
    SyncStatus,
    UpdateCategoryRequest,
    Viewer,
)
from org.models import Organization, OrgLog
from org.permissions import has_org_staff_access, is_org_roster_admin
from telemetry.logging import get_logger

log = get_logger(__name__)

ViewerUser = CustomUser | AnonymousUser
State = DiscordServerManagement.State
CategoryState = DiscordManagedCategory.State
_CAPPED_STATES = (CategoryState.ACTIVE, CategoryState.REMOVING)
_SLOTS: tuple[Slot, ...] = ("admin", "staff")
_LOG = {"system": "discord", "subsystem": "server_management"}
NAME_LIMIT = 5
SYNC_WINDOW_S = 30

DETAIL: dict[str, str] = {
    "not_permitted": "You do not have permission to change server management.",
    "not_found": "That organization or managed category does not exist.",
    "unverified_guild": (
        "Grant server management for this org's Discord server before setting it up."
    ),
    "stale_config": (
        "The connected server changed. Reset server management to set it up "
        "for the new server."
    ),
    "setup_incomplete": (
        "Finish setup first: verify the server, set both roles and add a category."
    ),
    "management_disabled": "Server management is not enabled for this org.",
    "role_already_set": "That role is already used for this slot.",
    "role_in_use": "That role is already managed by DraftForge.",
    "role_being_revoked": (
        "DraftForge is still removing that role from members. Try again later."
    ),
    "role_has_denies": (
        "This role has deny overrides in a managed category. Remove them in "
        "Discord first."
    ),
    "role_has_overwrites": (
        "Remove this role's overrides on these channels in Discord first."
    ),
    "role_has_permissions": (
        "This role has server-wide permissions. In Server Settings → Roles → "
        "the role → Permissions, click Clear permissions, then try again."
    ),
    "role_managed": "Roles managed by an integration cannot be used.",
    "role_held_by_bot": (
        "DraftForge's bot has this role. Choose a role the bot does not hold."
    ),
    "role_above_bot": (
        "That role is above the bot's top role. In Server Settings → Roles, "
        "drag the bot's role above it, then try again."
    ),
    "unknown_id": "That role or channel is not in this org's Discord server.",
    "not_category": "That channel is not a category.",
    "category_limit": f"An org can manage at most {CATEGORY_CAP} categories.",
    "category_in_use": "That category is already managed by DraftForge.",
    "category_not_empty": (
        "DraftForge only deletes a category it created once it has no channels."
    ),
    "category_full": "That category has no room for more channels.",
    "guild_channel_limit": "The Discord server has reached its channel limit.",
    "guild_role_limit": "The Discord server has reached its role limit.",
    "discord_authority_required": (
        "Only someone who can manage this in Discord can hand it to DraftForge."
    ),
    "discord_account_unlinked": (
        "Link your Discord account to DraftForge before adopting from Discord."
    ),
    "discord_account_unverified": (
        "Log in with Discord again so DraftForge can confirm your linked account."
    ),
    "confirm_required": "Confirm to continue.",
    "sync_in_progress": (
        "DraftForge is syncing or changing this server. Try again shortly."
    ),
    "bot_missing": "DraftForge's bot cannot reach this Discord server.",
    "discord_error": "Discord refused the change.",
    "rate_limited": "Discord is rate limiting requests. Try again shortly.",
    "invalid_request": "Invalid server management request.",
    "invalid_permissions": "Those permissions cannot be managed by DraftForge.",
}
CLEAR_PERMISSIONS_HELP = (
    "In Server Settings → Roles → the role → Permissions, click Clear "
    "permissions, then try again."
)


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: ServerManagementErrorCode,
        *,
        detail: str | None = None,
        **extra: Any,
    ) -> None:
        super().__init__(code)
        self.status: int = status
        self.code: ServerManagementErrorCode = code
        self.detail: str = detail or DETAIL.get(code, code)
        self.extra: dict[str, Any] = extra


def _error_response(exc: ApiError) -> Response:
    body = ServerManagementError(detail=exc.detail, code=exc.code, **exc.extra)
    response = Response(body.model_dump(mode="json"), status=exc.status)
    if exc.status == 429 and body.retry_after is not None:
        response["Retry-After"] = str(math.ceil(body.retry_after))
    return response


def _discord_error(error: Err, *, detail: str | None = None) -> ApiError:
    code = error.code
    if code in (
        DiscordWriteError.guild_role_limit,
        DiscordWriteError.guild_channel_limit,
        DiscordWriteError.category_full,
    ):
        return ApiError(409, code.value)
    if code is DiscordWriteError.bot_missing:
        return ApiError(409, "bot_missing")
    if code is DiscordWriteError.rate_limited:
        return ApiError(429, "rate_limited", retry_after=error.retry_after or 1.0)
    return ApiError(
        502 if code is DiscordWriteError.http_error else 409,
        "discord_error",
        detail=detail,
        discord_code=error.discord_code,
    )


def read_error(exc: GuildReadError) -> ApiError:
    if exc.reason == "bot_unavailable":
        return ApiError(409, "bot_missing")
    if exc.reason == "rate_limited":
        return ApiError(429, "rate_limited", retry_after=float(exc.retry_after or 1))
    return ApiError(
        502, "discord_error", detail=f"Could not read Discord: {exc.reason}"
    )


class DiscordServerSyncThrottle(SimpleRateThrottle):
    scope = "discord_server_sync"

    def __init__(self, org_pk: int | None = None) -> None:
        self.org_pk: int | None = org_pk
        self.expires_at: float | None = None

    def get_cache_key(self, request: Request, view: Any) -> str | None:
        pk = self.org_pk
        if pk is None and view is not None:
            pk = view.kwargs.get("pk")
        return f"dsm_sync_throttle:{pk}" if pk is not None else None

    def allow_request(self, request: Request, view: Any) -> bool:
        key = self.get_cache_key(request, view)
        if key is None:
            return True
        expires_at = time.time() + SYNC_WINDOW_S
        if cache.add(key, expires_at, SYNC_WINDOW_S):
            return True
        self.expires_at = cache.get(key)
        return False

    def wait(self) -> float | None:
        if self.expires_at is None:
            return float(SYNC_WINDOW_S)
        return max(0.0, self.expires_at - time.time())


def parse_body[M: BaseModel](model: type[M], data: Any) -> M:
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise ApiError(
            400,
            "invalid_request",
            missing=[".".join(str(p) for p in e["loc"]) for e in exc.errors()],
        ) from None


def _org(pk: int) -> Organization:
    org = Organization.objects.nocache().filter(pk=pk).first()
    if org is None:
        raise ApiError(404, "not_found")
    return org


def _management(org: Organization) -> DiscordServerManagement | None:
    return DiscordServerManagement.objects.filter(organization=org).first()


def _require_write(user: ViewerUser, org: Organization) -> None:
    if not is_org_roster_admin(user, org):
        raise ApiError(403, "not_permitted")


def _writable(
    user: ViewerUser, org: Organization
) -> tuple[DiscordServerManagement, str]:
    _require_write(user, org)
    row = _management(org)
    try:
        guild_id = require_fresh_guild(row, org)
    except ManagementConflict as exc:
        raise ApiError(409, exc.code) from None
    assert row is not None
    return row, guild_id


def _lock(row: DiscordServerManagement) -> DiscordServerManagement:
    locked = DiscordServerManagement.objects.select_for_update().get(pk=row.pk)
    org = _org(locked.organization_id)
    try:
        require_fresh_guild(locked, org)
    except ManagementConflict as exc:
        raise ApiError(409, exc.code) from None
    if locked.guild_id != row.guild_id:
        raise ApiError(409, "stale_config")
    return locked


def _bump(row: DiscordServerManagement, user: ViewerUser, **fields: Any) -> None:
    DiscordServerManagement.objects.filter(pk=row.pk).update(
        **fields,
        sync_generation=F("sync_generation") + 1,
        updated_by=user if isinstance(user, CustomUser) else None,
        updated_at=timezone.now(),
    )


def _orglog(
    org: Organization, user: ViewerUser, action: str, details: dict[str, Any]
) -> None:
    OrgLog.objects.create(
        organization=org,
        actor=user if isinstance(user, CustomUser) else None,
        action=action,
        details=details,
    )


def _actor_member(user: ViewerUser, guild_id: str, *, required: bool) -> Member | None:
    discord_id = getattr(user, "discordId", None)
    if not discord_id:
        if required:
            raise ApiError(409, "discord_account_unlinked")
        return None
    if not UserSocialAuth.objects.filter(
        user_id=user.pk, provider="discord", uid=str(discord_id)
    ).exists():
        if required:
            raise ApiError(409, "discord_account_unverified")
        return None
    result = discord_api.get_member(guild_id, str(discord_id))
    if isinstance(result, Err):
        if not required:
            return None
        if result.code in (DiscordWriteError.not_in_guild, DiscordWriteError.not_found):
            raise ApiError(403, "discord_authority_required")
        raise _discord_error(result)
    return result.value


def _snap(guild_id: str) -> GuildSnap:
    try:
        return read_live_guild_snap(guild_id)
    except GuildReadError as exc:
        raise read_error(exc) from None


def _names(snap: GuildSnap, ids: list[str]) -> list[str]:
    return [
        str((channel_by_id(snap, c) or {}).get("name") or c) for c in ids[:NAME_LIMIT]
    ]


def _category_plans(row: DiscordServerManagement) -> list[reconcile.CategoryPlan]:
    return [
        reconcile.CategoryPlan(
            c.channel_id,
            "active",
            int(c.authorized_mask),
            frozenset(str(x) for x in c.excluded_channel_ids or []),
            c.lobby_channel_id,
            frozenset(str(x) for x in c.approved_private_channel_ids or []),
        )
        for c in row.categories.filter(state=CategoryState.ACTIVE).order_by("pk")
    ]


def _flags(mask: int) -> list[Flag]:
    return [Flag(name) for name in mask_to_names(mask)]


def _item(ok: bool, reason: str | None = None) -> SetupItem:
    return SetupItem(status="ok" if ok else "missing", reason=None if ok else reason)


def _server_bits(snap: GuildSnap | GuildReadError | None) -> SetupItem:
    if snap is None:
        return _item(False, "unverified_guild")
    if isinstance(snap, GuildReadError):
        return _item(False, snap.reason)
    bot = snap.bot
    if bot.is_owner or bot.is_admin:
        return _item(True)
    missing = SERVER_MANAGEMENT_BITS & ~bot.guild_bits
    return _item(not missing, "missing: " + ", ".join(mask_to_names(missing)))


def _role_item(row: DiscordServerManagement, which: Slot) -> SetupItem:
    if not getattr(row, f"{which}_role_id"):
        return _item(False, "not_set")
    return _item(not getattr(row, f"{which}_role_missing"), "missing_in_discord")


def setup_missing(row: DiscordServerManagement, org: Organization) -> list[str]:
    missing: list[str] = []
    if not row.is_verified_fresh(org.discord_server_id):
        missing.append("verified_guild")
    for which in _SLOTS:
        if _role_item(row, which).status == "missing":
            missing.append(f"{which}_role")
    if not row.categories.filter(state=CategoryState.ACTIVE).exists():
        missing.append("category")
    return missing


def _slot(row: DiscordServerManagement, which: Slot) -> RoleSlotConfig:
    return RoleSlotConfig(
        id=getattr(row, f"{which}_role_id"),
        name=getattr(row, f"{which}_role_name"),
        origin=getattr(row, f"{which}_role_origin"),
        missing=getattr(row, f"{which}_role_missing"),
        permissions=_flags(int(getattr(row, f"{which}_permissions"))),
    )


def build_config(
    org: Organization,
    row: DiscordServerManagement | None,
    user: ViewerUser,
    *,
    snap: GuildSnap | GuildReadError | None = None,
) -> ServerManagementConfig:
    stored = row is not None
    row = row or DiscordServerManagement(organization=org)
    verified = bool(row.guild_id and row.verified_at)
    stale = verified and row.guild_id != org.discord_server_id
    if snap is None and verified and not stale:
        try:
            snap = read_guild_snap(row.guild_id or "")
        except GuildReadError as exc:
            snap = exc
    channels = snap if isinstance(snap, GuildSnap) else None
    wanted = row.admin_allow() | row.staff_allow()
    categories = list(row.categories.order_by("pk")) if stored else []
    linked, unlinked, unverified = roster_preview(org.pk)
    return ServerManagementConfig(
        enabled=row.state == State.ENABLED,
        state=row.state,
        guild_id=row.guild_id,
        verified=verified,
        stale=stale,
        verified_at=row.verified_at,
        admin_role=_slot(row, "admin"),
        staff_role=_slot(row, "staff"),
        categories=[
            ManagedCategoryConfig(
                id=c.pk,
                channel_id=c.channel_id,
                name=c.name,
                state=c.state,
                origin=c.origin,
                authorized_permissions=_flags(int(c.authorized_mask)),
                bits_not_authorized=_flags(wanted & ~int(c.authorized_mask)),
                excluded_channels=[
                    ChannelRef(
                        id=str(x),
                        name=str(
                            (
                                (channel_by_id(channels, str(x)) if channels else None)
                                or {}
                            ).get("name")
                            or x
                        ),
                    )
                    for x in sorted(
                        {str(i) for i in c.excluded_channel_ids or []}
                        | {
                            str(child["id"])
                            for child in (
                                children_of(channels, c.channel_id) if channels else []
                            )
                            if is_private(child, row.guild_id or "")
                            and str(child["id"])
                            not in (c.approved_private_channel_ids or [])
                        }
                    )
                ],
                lobby_channel_id=c.lobby_channel_id,
                last_applied_at=c.last_applied_at,
            )
            for c in categories
        ],
        sync=SyncStatus(
            state=row.sync_state,
            generation=row.sync_generation,
            requested_at=row.sync_requested_at,
            started_at=row.last_sync_started_at,
            finished_at=row.last_sync_finished_at,
            summary=row.last_sync_summary or {},
        ),
        role_members_preview=RoleMembersPreview(
            linked=linked, unlinked=unlinked, unverified_link=unverified
        ),
        setup=SetupChecklist(
            verified_guild=_item(
                verified and not stale, "stale_config" if stale else "unverified_guild"
            ),
            server_bits=_server_bits(snap if verified and not stale else None),
            admin_role=_role_item(row, "admin"),
            staff_role=_role_item(row, "staff"),
            category=_item(
                any(c.state == CategoryState.ACTIVE for c in categories), "not_set"
            ),
        ),
        viewer=Viewer(can_manage=is_org_roster_admin(user, org)),
    )


def _config_response(
    org: Organization, user: ViewerUser, status: int = 200
) -> Response:
    config = build_config(org, _management(org), user)
    return Response(config.model_dump(mode="json"), status=status)


def handle_api_errors(fn: Callable[..., Response]) -> Callable[..., Response]:
    def wrapped(request: Request, *args: Any, **kwargs: Any) -> Response:
        try:
            if request.method == "GET":
                return fn(request, *args, **kwargs)
            org = _org(kwargs["pk"])
            _require_write(request.user, org)
            lease = _revocation_lease(org.pk)
            try:
                with transaction.atomic():
                    Organization.objects.select_for_update().get(pk=org.pk)
                    row = _management(org)
                    if row is not None and fn.__name__ != "server_management_reset":
                        _lock(row)
                    return fn(request, *args, **kwargs)
            finally:
                if cache.get(org_lease_key(org.pk)) == lease:
                    cache.delete(org_lease_key(org.pk))
        except ApiError as exc:
            log.info(
                "dsm_api_refused",
                **_LOG,
                org_id=kwargs.get("pk"),
                code=exc.code,
                http_status=exc.status,
            )
            return _error_response(exc)
        except Exception as exc:
            log.error(
                "dsm_operation_failed",
                **_LOG,
                org_id=kwargs.get("pk"),
                operation=fn.__name__,
                error_type=type(exc).__name__,
            )
            raise

    wrapped.__name__ = fn.__name__
    wrapped.__doc__ = fn.__doc__
    return wrapped


def _patch_masks(
    body: ServerManagementPatch, row: DiscordServerManagement
) -> dict[Slot, int]:
    masks: dict[Slot, int] = {}
    for which in _SLOTS:
        names = getattr(body, f"{which}_permissions")
        if names is None:
            continue
        try:
            masks[which] = names_to_mask(names)
        except ValueError:
            raise ApiError(400, "invalid_permissions") from None
    return masks


def _rename(
    row: DiscordServerManagement, guild_id: str, which: Slot, name: str
) -> None:
    role_id = getattr(row, f"{which}_role_id")
    if not role_id:
        return
    result = discord_api.edit_role(
        guild_id, role_id, name=name, reason="Rename DF role"
    )
    if isinstance(result, Err):
        if result.code is DiscordWriteError.missing_permissions:
            try:
                snap = read_live_guild_snap(guild_id)
            except GuildReadError:
                snap = None
            role = (
                next((r for r in snap.roles if r.id == role_id), None) if snap else None
            )
            if (
                snap
                and role
                and not hierarchy_ok(
                    snap.bot.top_position,
                    snap.bot.top_role_id,
                    role.position,
                    role.id,
                    snap.bot.is_owner,
                )
            ):
                raise ApiError(409, "role_above_bot")
        raise _discord_error(result)
    log.info(
        "dsm_discord_role_renamed", **_LOG, org_id=row.organization_id, role_id=role_id
    )


def _widen(
    row: DiscordServerManagement,
    guild_id: str,
    user: ViewerUser,
    requested: int,
) -> list[tuple[int, int, dict[str, Any]]]:
    targets = [
        c
        for c in row.categories.filter(
            state=CategoryState.ACTIVE, origin=DiscordManagedCategory.Origin.ADOPTED
        ).order_by("pk")
        if requested & ~int(c.authorized_mask)
    ]
    if not targets:
        return []
    member = _actor_member(user, guild_id, required=False)
    if member is None:
        return []
    try:
        snap = read_live_guild_snap(guild_id)
    except GuildReadError:
        return []
    widened: list[tuple[int, int, dict[str, Any]]] = []
    for category in targets:
        bits = category_authority(snap, member, category.channel_id)
        if bits & CATEGORY_AUTHORITY != CATEGORY_AUTHORITY:
            continue
        old = int(category.authorized_mask)
        authorized = bits & MANAGEABLE_OVERWRITE_MASK
        excluded = set(str(c) for c in category.excluded_channel_ids or [])
        for child in children_of(snap, category.channel_id):
            if str(child["id"]) not in excluded and (
                not is_private(child, guild_id)
                or str(child["id"]) in (category.approved_private_channel_ids or [])
            ):
                authorized &= channel_authority(snap, member, str(child["id"]))
        new = old | authorized
        if new != old:
            widened.append(
                (
                    category.pk,
                    new,
                    {
                        "category_id": category.channel_id,
                        "added": mask_to_names(new & ~old),
                    },
                )
            )
    return widened


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def server_management_config(request: Request, pk: int) -> Response:
    org = _org(pk)
    if request.method == "GET":
        if not has_org_staff_access(request.user, org):
            raise ApiError(403, "not_permitted")
        return _config_response(org, request.user)
    row, guild_id = _writable(request.user, org)
    body = parse_body(ServerManagementPatch, request.data)
    masks = _patch_masks(body, row)
    updates: dict[str, Any] = {}
    changes: dict[str, Any] = {}
    for which in _SLOTS:
        name = getattr(body, f"{which}_role_name")
        if name is not None and name != getattr(row, f"{which}_role_name"):
            updates[f"{which}_role_name"] = name
        if which in masks and masks[which] != int(getattr(row, f"{which}_permissions")):
            old = int(getattr(row, f"{which}_permissions"))
            updates[f"{which}_permissions"] = str(masks[which])
            changes[f"{which}_permissions"] = {
                "added": mask_to_names(masks[which] & ~old),
                "removed": mask_to_names(old & ~masks[which]),
            }
    if body.enabled is True and row.state != State.ENABLED:
        missing = setup_missing(row, org)
        if missing:
            raise ApiError(409, "setup_incomplete", missing=missing)
    for which in _SLOTS:
        if f"{which}_role_name" in updates:
            _rename(row, guild_id, which, updates[f"{which}_role_name"])
    new_union = masks.get("admin", row.admin_allow()) | masks.get(
        "staff", row.staff_allow()
    )
    widened = _widen(row, guild_id, request.user, new_union) if masks else []
    with transaction.atomic():
        locked = _lock(row)
        state_action: str | None = None
        if body.enabled is True and locked.state != State.ENABLED:
            missing = setup_missing(locked, org)
            if missing:
                raise ApiError(409, "setup_incomplete", missing=missing)
            updates["state"] = State.ENABLED
            state_action = "discord_management_enable"
        elif body.enabled is False and locked.state == State.ENABLED:
            updates["state"] = State.REVOKING
            state_action = "discord_management_disable"
        if updates:
            _bump(locked, request.user, **updates)
        for category_pk, mask, _ in widened:
            DiscordManagedCategory.objects.filter(pk=category_pk).update(
                authorized_mask=str(mask)
            )
        changed = sorted(k for k in updates if k != "state")
        if changed:
            _orglog(
                org,
                request.user,
                "discord_management_update",
                {"changed": changed, **changes},
            )
        if state_action:
            _orglog(org, request.user, state_action, {"state": updates["state"]})
        for _, _, entry in widened:
            _orglog(org, request.user, "discord_permissions_authorized", entry)
        if updates or widened:
            enqueue_on_commit([org.pk], "config_updated")
    log.info(
        "dsm_config_updated",
        **_LOG,
        org_id=org.pk,
        changed=sorted(updates),
        widened=len(widened),
    )
    return _config_response(org, request.user)


def _role_in_use(row: DiscordServerManagement, guild_id: str, role_id: str) -> bool:
    return (
        DiscordServerManagement.objects.all()
        .exclude(pk=row.pk)
        .filter(Q(admin_role_id=role_id) | Q(staff_role_id=role_id))
        .exists()
    )


def _open_revocation_orgs(guild_id: str, role_id: str) -> set[int | None]:
    return set(
        DiscordRoleRevocation.objects.filter(
            guild_id=guild_id, role_id=role_id, state__in=OPEN_REVOCATION_STATES
        ).values_list("org_id", flat=True)
    )


def _member_count(guild_id: str, role_id: str) -> int | None:
    members = discord_api.list_members(guild_id)
    if isinstance(members, Err):
        log.warning("dsm_adopt_member_count_failed", **_LOG, error=members.code.value)
        return None
    return sum(
        1 for m in members.value if role_id in {str(r) for r in m.get("roles") or []}
    )


def _validate_adopt(
    row: DiscordServerManagement,
    guild_id: str,
    user: ViewerUser,
    body: SetRoleRequest,
) -> tuple[str, int, bool]:
    role_id = body.role_id or ""
    if role_id == getattr(row, f"{body.which}_role_id"):
        raise ApiError(409, "role_already_set")
    other: Slot = "staff" if body.which == "admin" else "admin"
    if role_id == getattr(row, f"{other}_role_id") or _role_in_use(
        row, guild_id, role_id
    ):
        raise ApiError(409, "role_in_use")
    owners = _open_revocation_orgs(guild_id, role_id)
    if owners - {row.organization_id}:
        raise ApiError(409, "role_being_revoked")
    cancel_own = bool(owners)
    snap = _snap(guild_id)
    role = next((r for r in snap.roles if r.id == role_id), None)
    if role is None or role_id == guild_id:
        raise ApiError(400, "unknown_id")
    if role.managed:
        raise ApiError(409, "role_managed")
    if role_id in snap.bot.member_role_ids:
        raise ApiError(409, "role_held_by_bot")
    if not hierarchy_ok(
        snap.bot.top_position,
        snap.bot.top_role_id,
        role.position,
        role.id,
        snap.bot.is_owner,
    ):
        raise ApiError(409, "role_above_bot")
    member = _actor_member(user, guild_id, required=True)
    assert member is not None
    if not role_adopt_authority(snap, member, role_id):
        raise ApiError(403, "discord_authority_required")
    plans = _category_plans(row)
    managed = reconcile.managed_target_ids(plans, snap.channels)
    targets = [c for c in snap.channels if str(c["id"]) in managed]
    denies = role_denies_in(role_id, targets)
    if denies:
        raise ApiError(409, "role_has_denies", channels=_names(snap, denies))
    outside = reconcile.outside_overwrites(role_id, snap.channels, managed)
    if outside:
        raise ApiError(409, "role_has_overwrites", channels=_names(snap, outside))
    if role.permissions and not body.clear_permissions:
        raise ApiError(
            409,
            "role_has_permissions",
            missing=mask_to_names(role.permissions),
        )
    if not body.confirm:
        raise ApiError(
            409,
            "confirm_required",
            confirm=ConfirmRequired(
                existing_member_count=_member_count(guild_id, role_id),
                bits_to_clear=_flags(role.permissions) if role.permissions else None,
            ),
        )
    return role.name, role.permissions, cancel_own


def _revocation_lease(org_pk: int) -> str:
    lease = uuid4().hex
    if not cache.add(org_lease_key(org_pk), lease, LEASE_TTL_S):
        raise ApiError(409, "sync_in_progress")
    return lease


@contextmanager
def _binding_lease(role_id: str) -> Iterator[None]:
    key = f"dsm_role_binding:{role_id}"
    lease = uuid4().hex
    if not cache.add(key, lease, LEASE_TTL_S):
        raise ApiError(409, "role_in_use")
    try:
        yield
    finally:
        if cache.get(key) == lease:
            cache.delete(key)


def _replace_slot(
    row: DiscordServerManagement,
    org: Organization,
    user: ViewerUser,
    which: Slot,
    role_id: str,
    origin: str,
    name: str,
) -> list[int]:
    other: Slot = "staff" if which == "admin" else "admin"
    if role_id == getattr(row, f"{other}_role_id") or _role_in_use(
        row, row.guild_id or "", role_id
    ):
        raise ApiError(409, "role_in_use")
    revocation_ids: list[int] = []
    old_id = getattr(row, f"{which}_role_id")
    if old_id:
        revocation = lifecycle.enqueue_role_revocation(
            row, which, DiscordRoleRevocation.Reason.ROLE_REPLACED
        )
        if revocation is not None:
            revocation_ids.append(revocation.pk)
        _orglog(
            org,
            user,
            "discord_role_replace",
            {
                "which": which,
                "old_role_id": old_id,
                "role_id": role_id,
                "revocation_ids": revocation_ids,
            },
        )
    _bump(
        row,
        user,
        **{
            f"{which}_role_id": role_id,
            f"{which}_role_origin": origin,
            f"{which}_role_missing": False,
            f"{which}_role_name": name[:100],
        },
    )
    return revocation_ids


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def server_management_roles(request: Request, pk: int) -> Response:
    org = _org(pk)
    row, guild_id = _writable(request.user, org)
    body = parse_body(SetRoleRequest, request.data)
    if body.mode == "create":
        name = getattr(row, f"{body.which}_role_name")
        result = discord_api.create_role(guild_id, name, "Create DF role")
        if isinstance(result, Err):
            raise _discord_error(result)
        role_id = str(result.value["id"])
        log.info("dsm_discord_role_created", **_LOG, org_id=org.pk, role_id=role_id)
        with _binding_lease(role_id), transaction.atomic():
            locked = _lock(row)
            _replace_slot(
                locked, org, request.user, body.which, role_id, "created", name
            )
            _orglog(
                org,
                request.user,
                "discord_role_create",
                {"which": body.which, "role_id": role_id},
            )
            enqueue_on_commit([org.pk], "role_created")
        log.info("dsm_role_created", **_LOG, org_id=org.pk, which=body.which)
        return _config_response(org, request.user, 201)
    role_id = body.role_id or ""
    with _binding_lease(role_id):
        name, permissions, cancel_own = _validate_adopt(
            row, guild_id, request.user, body
        )
        if permissions and body.clear_permissions:
            cleared = discord_api.edit_role(
                guild_id,
                role_id,
                permissions="0",
                reason="Clear DF role permissions",
            )
            if isinstance(cleared, Err):
                raise _discord_error(cleared, detail=CLEAR_PERMISSIONS_HELP)
            log.info("dsm_discord_role_cleared", **_LOG, org_id=org.pk, role_id=role_id)
        with transaction.atomic():
            locked = _lock(row)
            if getattr(locked, f"{body.which}_role_id") == role_id:
                raise ApiError(409, "role_already_set")
            _replace_slot(
                locked, org, request.user, body.which, role_id, "adopted", name
            )
            if cancel_own:
                lifecycle.cancel_own_revocation(locked, role_id)
            _orglog(
                org,
                request.user,
                "discord_role_adopt",
                {
                    "which": body.which,
                    "role_id": role_id,
                    "cleared_permissions": mask_to_names(permissions),
                },
            )
            enqueue_on_commit([org.pk], "role_adopted")
    log.info("dsm_role_adopted", **_LOG, org_id=org.pk, which=body.which)
    return _config_response(org, request.user, 201)


def _category_cap(row: DiscordServerManagement) -> None:
    if row.categories.filter(state__in=_CAPPED_STATES).count() >= CATEGORY_CAP:
        raise ApiError(409, "category_limit")


def _adopt_category(
    row: DiscordServerManagement,
    guild_id: str,
    user: ViewerUser,
    body: AddCategoryRequest,
) -> tuple[str, int, list[str]]:
    channel_id = body.channel_id or ""
    if DiscordManagedCategory.objects.filter(
        guild_id=guild_id, channel_id=channel_id
    ).exists():
        raise ApiError(409, "category_in_use")
    snap = _snap(guild_id)
    channel = channel_by_id(snap, channel_id)
    if channel is None:
        raise ApiError(400, "unknown_id")
    if int(channel.get("type") or -1) != 4:
        raise ApiError(409, "not_category")
    member = _actor_member(user, guild_id, required=True)
    assert member is not None
    bits = category_authority(snap, member, channel_id)
    if bits & CATEGORY_AUTHORITY != CATEGORY_AUTHORITY:
        raise ApiError(403, "discord_authority_required")
    mask = bits & MANAGEABLE_OVERWRITE_MASK
    excluded = child_exclusions(snap, member, channel_id, mask)
    role_ids = {r for r in (row.admin_role_id, row.staff_role_id) if r}
    replaced = [
        str(c["id"])
        for c in [channel, *children_of(snap, channel_id)]
        if str(c["id"]) not in excluded
        and any(
            str(o.get("id")) in role_ids and int(o.get("deny") or 0)
            for o in c.get("permission_overwrites") or []
        )
    ]
    unauthorized = (row.admin_allow() | row.staff_allow()) & ~mask
    if not body.confirm:
        raise ApiError(
            409,
            "confirm_required",
            confirm=ConfirmRequired(
                excluded_channels=[
                    ChannelRef(id=c, name=n)
                    for c, n in zip(excluded, _names_all(snap, excluded), strict=True)
                ],
                replaced_overwrites=[
                    ChannelRef(id=c, name=n)
                    for c, n in zip(replaced, _names_all(snap, replaced), strict=True)
                ],
                unauthorized_bits=_flags(unauthorized),
            ),
        )
    return str(channel.get("name") or ""), mask, excluded


def _names_all(snap: GuildSnap, ids: list[str]) -> list[str]:
    return [str((channel_by_id(snap, c) or {}).get("name") or c) for c in ids]


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def server_management_categories(request: Request, pk: int) -> Response:
    org = _org(pk)
    row, guild_id = _writable(request.user, org)
    body = parse_body(AddCategoryRequest, request.data)
    _category_cap(row)
    if body.mode == "create":
        name = body.name or ""
        result = discord_api.create_category(guild_id, name, "Create DF category")
        if isinstance(result, Err):
            raise _discord_error(result)
        channel_id = str(result.value["id"])
        log.info(
            "dsm_discord_category_created", **_LOG, org_id=org.pk, channel_id=channel_id
        )
        mask = MANAGEABLE_OVERWRITE_MASK
        excluded: list[str] = []
        origin = DiscordManagedCategory.Origin.CREATED
    else:
        name, mask, excluded = _adopt_category(row, guild_id, request.user, body)
        channel_id = body.channel_id or ""
        origin = DiscordManagedCategory.Origin.ADOPTED
    try:
        with transaction.atomic():
            locked = _lock(row)
            _category_cap(locked)
            DiscordManagedCategory.objects.create(
                management=locked,
                guild_id=guild_id,
                channel_id=channel_id,
                name=name[:100],
                origin=origin,
                authorized_mask=str(mask),
                excluded_channel_ids=excluded,
            )
            _bump(locked, request.user)
            _orglog(
                org,
                request.user,
                "discord_category_add",
                {
                    "channel_id": channel_id,
                    "origin": origin,
                    "excluded": len(excluded),
                    "unauthorized": mask_to_names(
                        (locked.admin_allow() | locked.staff_allow()) & ~mask
                    ),
                },
            )
            enqueue_on_commit([org.pk], "category_added")
    except IntegrityError:
        raise ApiError(409, "category_in_use") from None
    log.info("dsm_category_added", **_LOG, org_id=org.pk, origin=origin)
    return _config_response(org, request.user, 201)


def _category(row: DiscordServerManagement, cat_pk: int) -> DiscordManagedCategory:
    category = DiscordManagedCategory.objects.filter(pk=cat_pk, management=row).first()
    if category is None:
        raise ApiError(404, "not_found")
    return category


def _update_category(
    request: Request,
    org: Organization,
    row: DiscordServerManagement,
    guild_id: str,
    category: DiscordManagedCategory,
) -> Response:
    body = parse_body(UpdateCategoryRequest, request.data)
    if category.state != CategoryState.ACTIVE:
        raise ApiError(409, "unknown_id", detail="That category is not active.")
    lobby = body.lobby_channel_id
    if lobby is not None:
        snap = _snap(guild_id)
        channel = channel_by_id(snap, lobby)
        if (
            channel is None
            or int(channel.get("type") or -1) not in VOICE_TYPES
            or str(channel.get("parent_id") or "") != category.channel_id
        ):
            raise ApiError(
                400,
                "unknown_id",
                detail="The lobby must be a voice channel inside this category.",
            )
    with transaction.atomic():
        locked = _lock(row)
        DiscordManagedCategory.objects.filter(pk=category.pk).update(
            lobby_channel_id=lobby
        )
        _bump(locked, request.user)
        _orglog(
            org,
            request.user,
            "discord_management_update",
            {"changed": ["lobby_channel_id"], "category_id": category.channel_id},
        )
        enqueue_on_commit([org.pk], "category_updated")
    return _config_response(org, request.user)


def _remove_category(
    request: Request,
    org: Organization,
    row: DiscordServerManagement,
    guild_id: str,
    category: DiscordManagedCategory,
) -> Response:
    details: dict[str, Any] = {"channel_id": category.channel_id}
    if category.state == CategoryState.MISSING:
        with transaction.atomic():
            category.delete()
            _orglog(org, request.user, "discord_category_remove", details)
        return _config_response(org, request.user)
    delete_channel = request.query_params.get("delete_channel") == "true"
    if delete_channel and category.origin == DiscordManagedCategory.Origin.CREATED:
        snap = _snap(guild_id)
        if children_of(snap, category.channel_id):
            raise ApiError(409, "category_not_empty")
        result = discord_api.delete_channel(category.channel_id, "Remove DF category")
        if isinstance(result, Err) and result.code is not DiscordWriteError.not_found:
            raise _discord_error(result)
        with transaction.atomic():
            locked = _lock(row)
            category.delete()
            _bump(locked, request.user)
            _orglog(
                org,
                request.user,
                "discord_category_remove",
                {**details, "channel_deleted": True},
            )
            enqueue_on_commit([org.pk], "category_removed")
        return _config_response(org, request.user)
    if category.state != CategoryState.REMOVING:
        with transaction.atomic():
            locked = _lock(row)
            DiscordManagedCategory.objects.filter(pk=category.pk).update(
                state=CategoryState.REMOVING
            )
            _bump(locked, request.user)
            _orglog(org, request.user, "discord_category_remove", details)
            enqueue_on_commit([org.pk], "category_removed")
    return _config_response(org, request.user)


@api_view(["PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def server_management_category(request: Request, pk: int, cat_pk: int) -> Response:
    org = _org(pk)
    row, guild_id = _writable(request.user, org)
    category = _category(row, cat_pk)
    if request.method == "PATCH":
        return _update_category(request, org, row, guild_id, category)
    return _remove_category(request, org, row, guild_id, category)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def server_management_category_include(
    request: Request, pk: int, cat_pk: int
) -> Response:
    org = _org(pk)
    row, guild_id = _writable(request.user, org)
    body = parse_body(IncludeChannelRequest, request.data)
    category = _category(row, cat_pk)
    excluded = [str(c) for c in category.excluded_channel_ids or []]
    if category.state != CategoryState.ACTIVE:
        raise ApiError(409, "unknown_id")
    member = _actor_member(request.user, guild_id, required=True)
    assert member is not None
    snap = _snap(guild_id)
    child = channel_by_id(snap, body.channel_id)
    if child is None or str(child.get("parent_id") or "") != category.channel_id:
        raise ApiError(400, "unknown_id")
    if body.channel_id not in excluded and (
        not is_private(child, guild_id)
        or body.channel_id in (category.approved_private_channel_ids or [])
    ):
        raise ApiError(400, "unknown_id")
    bits = channel_authority(snap, member, body.channel_id)
    required = CHILD_AUTHORITY | int(category.authorized_mask)
    if bits & required != required:
        raise ApiError(403, "discord_authority_required")
    with transaction.atomic():
        locked = _lock(row)
        category = _category(locked, category.pk)
        if category.state != CategoryState.ACTIVE:
            raise ApiError(409, "unknown_id")
        excluded = [str(c) for c in category.excluded_channel_ids or []]
        DiscordManagedCategory.objects.filter(pk=category.pk).update(
            excluded_channel_ids=[c for c in excluded if c != body.channel_id],
            approved_private_channel_ids=sorted(
                {str(c) for c in category.approved_private_channel_ids or []}
                | {body.channel_id}
            ),
        )
        _bump(locked, request.user)
        _orglog(
            org,
            request.user,
            "discord_category_include",
            {"category_id": category.channel_id, "channel_id": body.channel_id},
        )
        enqueue_on_commit([org.pk], "category_include")
    return _config_response(org, request.user)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def server_management_sync(request: Request, pk: int) -> Response:
    org = _org(pk)
    row, _ = _writable(request.user, org)
    if row.state not in (State.ENABLED, State.REVOKING):
        raise ApiError(409, "management_disabled")
    throttle = DiscordServerSyncThrottle(org.pk)
    if not throttle.allow_request(request, None):
        raise ApiError(429, "rate_limited", retry_after=throttle.wait())
    enqueue_management_sync(org.pk, "manual")
    log.info("dsm_sync_requested", **_LOG, org_id=org.pk)
    return Response(SyncQueued().model_dump(mode="json"), status=202)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@handle_api_errors
def server_management_reset(request: Request, pk: int) -> Response:
    org = _org(pk)
    _require_write(request.user, org)
    row = _management(org)
    if row is None or not row.guild_id:
        raise ApiError(409, "unverified_guild")
    actor = request.user if isinstance(request.user, CustomUser) else None
    with transaction.atomic():
        revocation_ids = lifecycle.switch_management_guild(
            row, None, reason="reset", actor=actor
        )
    log.info("dsm_reset", **_LOG, org_id=org.pk, revocations=len(revocation_ids))
    return _config_response(org, request.user)
