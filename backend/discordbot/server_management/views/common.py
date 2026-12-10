from collections.abc import Callable
from typing import Any
from uuid import uuid4

from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.request import Request
from rest_framework.response import Response
from social_django.models import UserSocialAuth

from app.models import CustomUser
from discordbot.models_server_management import (
    DiscordManagedCategory,
    DiscordServerManagement,
)
from discordbot.server_management import discord_api, reconcile
from discordbot.server_management.authority import (
    GuildReadError,
    channel_by_id,
    read_live_guild_snap,
)
from discordbot.server_management.checks import (
    ManagementConflict,
    require_fresh_guild,
)
from discordbot.server_management.constants import LEASE_TTL_S, org_lease_key
from discordbot.server_management.discord_api import DiscordWriteError, Err
from discordbot.server_management.reconcile import GuildSnap, Member
from discordbot.server_management.schemas import Slot
from discordbot.server_management.views.errors import (
    ApiError,
    _discord_error,
    _error_response,
    read_error,
)
from org.models import Organization, OrgLog
from org.permissions import is_org_roster_admin
from telemetry.logging import get_logger

log = get_logger(__name__)

ViewerUser = CustomUser | AnonymousUser
State = DiscordServerManagement.State
CategoryState = DiscordManagedCategory.State
_CAPPED_STATES = (CategoryState.ACTIVE, CategoryState.REMOVING)
_SLOTS: tuple[Slot, ...] = ("admin", "staff")
_LOG = {"system": "discord", "subsystem": "server_management"}
NAME_LIMIT = 5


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


def _names_all(snap: GuildSnap, ids: list[str]) -> list[str]:
    return [str((channel_by_id(snap, c) or {}).get("name") or c) for c in ids]


def _revocation_lease(org_pk: int) -> str:
    lease = uuid4().hex
    if not cache.add(org_lease_key(org_pk), lease, LEASE_TTL_S):
        raise ApiError(409, "sync_in_progress")
    return lease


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
