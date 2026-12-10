from typing import Any

from django.db import IntegrityError, transaction
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from discordbot.models_server_management import (
    DiscordManagedCategory,
    DiscordServerManagement,
)
from discordbot.permissions.effective import VOICE_TYPES
from discordbot.server_management import discord_api
from discordbot.server_management.authority import (
    CATEGORY_AUTHORITY,
    CHILD_AUTHORITY,
    category_authority,
    channel_authority,
    channel_by_id,
    child_exclusions,
    children_of,
    is_private,
)
from discordbot.server_management.constants import (
    CATEGORY_CAP,
    MANAGEABLE_OVERWRITE_MASK,
    mask_to_names,
)
from discordbot.server_management.discord_api import DiscordWriteError, Err
from discordbot.server_management.hooks import enqueue_on_commit
from discordbot.server_management.schemas import (
    AddCategoryRequest,
    ChannelRef,
    ConfirmRequired,
    IncludeChannelRequest,
    UpdateCategoryRequest,
)
from discordbot.server_management.views.build import _config_response, _flags
from discordbot.server_management.views.common import (
    _CAPPED_STATES,
    _LOG,
    CategoryState,
    ViewerUser,
    _actor_member,
    _bump,
    _lock,
    _names_all,
    _org,
    _orglog,
    _snap,
    _writable,
    handle_api_errors,
)
from discordbot.server_management.views.errors import (
    ApiError,
    _discord_error,
    parse_body,
)
from org.models import Organization
from telemetry.logging import get_logger

log = get_logger(__name__)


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
