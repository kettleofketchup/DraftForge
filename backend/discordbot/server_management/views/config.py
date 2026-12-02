from typing import Any

from django.db import transaction
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from discordbot.models_server_management import (
    DiscordManagedCategory,
    DiscordServerManagement,
)
from discordbot.permissions.hierarchy import hierarchy_ok
from discordbot.server_management import discord_api
from discordbot.server_management.authority import (
    CATEGORY_AUTHORITY,
    GuildReadError,
    category_authority,
    channel_authority,
    children_of,
    is_private,
    read_live_guild_snap,
)
from discordbot.server_management.constants import (
    MANAGEABLE_OVERWRITE_MASK,
    mask_to_names,
    names_to_mask,
)
from discordbot.server_management.discord_api import DiscordWriteError, Err
from discordbot.server_management.hooks import enqueue_on_commit
from discordbot.server_management.schemas import ServerManagementPatch, Slot
from discordbot.server_management.views.build import _config_response, setup_missing
from discordbot.server_management.views.common import (
    _LOG,
    _SLOTS,
    CategoryState,
    State,
    ViewerUser,
    _actor_member,
    _bump,
    _lock,
    _org,
    _orglog,
    _writable,
    handle_api_errors,
)
from discordbot.server_management.views.errors import (
    ApiError,
    _discord_error,
    parse_body,
)
from org.permissions import has_org_staff_access
from telemetry.logging import get_logger

log = get_logger(__name__)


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
