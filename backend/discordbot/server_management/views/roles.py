from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from discordbot.models_server_management import (
    DiscordRoleRevocation,
    DiscordServerManagement,
)
from discordbot.permissions.hierarchy import hierarchy_ok
from discordbot.server_management import discord_api, lifecycle, reconcile
from discordbot.server_management.authority import (
    role_adopt_authority,
    role_denies_in,
)
from discordbot.server_management.constants import LEASE_TTL_S, mask_to_names
from discordbot.server_management.discord_api import Err
from discordbot.server_management.hooks import enqueue_on_commit
from discordbot.server_management.plan import OPEN_REVOCATION_STATES
from discordbot.server_management.schemas import (
    ConfirmRequired,
    SetRoleRequest,
    Slot,
)
from discordbot.server_management.views.build import _config_response, _flags
from discordbot.server_management.views.common import (
    _LOG,
    ViewerUser,
    _actor_member,
    _bump,
    _category_plans,
    _lock,
    _names,
    _org,
    _orglog,
    _snap,
    _writable,
    handle_api_errors,
)
from discordbot.server_management.views.errors import (
    CLEAR_PERMISSIONS_HELP,
    ApiError,
    _discord_error,
    parse_body,
)
from org.models import Organization
from telemetry.logging import get_logger

log = get_logger(__name__)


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
