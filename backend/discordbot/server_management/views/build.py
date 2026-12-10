from rest_framework.response import Response

from discordbot.models_server_management import DiscordServerManagement
from discordbot.permissions.flags import PermissionFlag as Flag
from discordbot.server_management.authority import (
    GuildReadError,
    channel_by_id,
    children_of,
    is_private,
    read_guild_snap,
)
from discordbot.server_management.constants import (
    SERVER_MANAGEMENT_BITS,
    mask_to_names,
)
from discordbot.server_management.plan import roster_preview
from discordbot.server_management.reconcile import GuildSnap
from discordbot.server_management.schemas import (
    ChannelRef,
    ManagedCategoryConfig,
    RoleMembersPreview,
    RoleSlotConfig,
    ServerManagementConfig,
    SetupChecklist,
    SetupItem,
    Slot,
    SyncStatus,
    Viewer,
)
from discordbot.server_management.views.common import (
    _SLOTS,
    CategoryState,
    State,
    ViewerUser,
    _management,
)
from org.models import Organization
from org.permissions import is_org_roster_admin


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
