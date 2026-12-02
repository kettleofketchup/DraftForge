"""Connect an organization to its Discord server through the bot install flow."""

import re
from typing import Any, Final, TypedDict
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.db import transaction
from django.http import HttpRequest, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_GET
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request

from app.models import CustomUser
from discordbot.install_schemas import (
    DiscordBotStatus,
    DiscordConnectError,
    DiscordInstallLink,
    InstallTier,
)
from discordbot.models import DiscordServerManagement
from discordbot.permissions.flags import BIT, PermissionFlag
from discordbot.permissions.reader import (
    SnapshotReader,
    invalidate_guild_snapshots,
    source_for,
)
from discordbot.server_management import discord_api
from discordbot.server_management.constants import SERVER_MANAGEMENT_BITS
from discordbot.server_management.lifecycle import switch_management_guild
from discordbot.services.discord_members import DISCORD_HTTP_TIMEOUT_S
from discordbot.services.users import (
    BOT_ACCESS_CACHE_TTL,
    bot_access_cache_key,
    check_bot_guild_access,
)
from org.discord_sync.config import set_linked_guild
from org.models import Organization, OrgLog
from org.permissions import (
    has_org_admin_access,
    has_org_staff_access,
    is_org_roster_admin,
)
from telemetry.logging import get_logger

log = get_logger(__name__)

STATE_SALT: Final = "discordbot.install"
STATE_MAX_AGE_S: Final = 15 * 60
CALLBACK_PATH: Final = "/api/discord/install/callback/"
INSTALL_PARAMS_CACHE_KEY: Final = "discord_app_install_params"
INSTALL_PARAMS_CACHE_TTL: Final = 60 * 60
DEFAULT_SCOPES: Final = ("bot", "applications.commands")
DEFAULT_PERMISSIONS: Final = "68672"
GUILD_ID_RE: Final = re.compile(r"^\d{17,20}$")


class InstallParams(TypedDict):
    app_id: str
    scopes: list[str]
    permissions: str


def callback_url() -> str:
    return f"{settings.SITE_URL.rstrip('/')}{CALLBACK_PATH}"


def _bot_headers() -> dict[str, str]:
    return {"Authorization": f"Bot {settings.DISCORD_BOT_TOKEN}"}


def install_params() -> InstallParams | None:
    """The bot application's id and default install scopes/permissions."""
    cached: InstallParams | None = cache.get(INSTALL_PARAMS_CACHE_KEY)
    if cached is not None:
        return cached
    if not settings.DISCORD_BOT_TOKEN:
        return None
    try:
        response = requests.get(
            f"{settings.DISCORD_API_BASE_URL}/applications/@me",
            headers=_bot_headers(),
            timeout=DISCORD_HTTP_TIMEOUT_S,
        )
    except requests.exceptions.RequestException:
        log.warning(
            "install_params_fetch_failed",
            system="discord",
            subsystem="install",
            exc_info=True,
        )
        return None
    if response.status_code != 200:
        log.warning(
            "install_params_fetch_failed",
            system="discord",
            subsystem="install",
            status=response.status_code,
        )
        return None

    data: dict[str, Any] = response.json()
    configured: dict[str, Any] = data.get("install_params") or {}
    scopes = list(configured.get("scopes") or DEFAULT_SCOPES)
    if "bot" not in scopes:
        scopes.insert(0, "bot")
    params: InstallParams = {
        "app_id": str(data["id"]),
        "scopes": scopes,
        "permissions": str(configured.get("permissions") or DEFAULT_PERMISSIONS),
    }
    cache.set(INSTALL_PARAMS_CACHE_KEY, params, timeout=INSTALL_PARAMS_CACHE_TTL)
    return params


def fetch_bot_guild(guild_id: str) -> dict[str, Any] | None:
    """The guild as the bot sees it, or None when the bot is not in it."""
    if not settings.DISCORD_BOT_TOKEN:
        return None
    try:
        response = requests.get(
            f"{settings.DISCORD_API_BASE_URL}/guilds/{guild_id}",
            headers=_bot_headers(),
            timeout=DISCORD_HTTP_TIMEOUT_S,
        )
    except requests.exceptions.RequestException:
        return None
    if response.status_code != 200:
        return None
    return response.json()


def integration_role_bits(guild_id: str | None) -> int:
    """Known non-Administrator permissions of the bot integration role."""
    if not guild_id or not GUILD_ID_RE.match(guild_id):
        return 0
    try:
        bundle = SnapshotReader(source_for(guild_id), budget_s=5.0).guild_bundle(
            guild_id, True
        )
    except ValueError:
        return 0
    guild, member = bundle.guild, bundle.member
    if bundle.error or guild is None or member is None:
        return 0
    bits = 0
    for role_id in member.role_ids:
        role = guild.roles.get(role_id)
        if role is not None and role.managed and role.bot_id == member.user_id:
            bits |= role.permissions
    return bits & ~BIT[PermissionFlag.ADMINISTRATOR]


def tier_permissions(
    params: InstallParams, tier: InstallTier, preserved: int = 0
) -> str:
    requested = int(params["permissions"]) | preserved
    if tier == InstallTier.SERVER_MANAGEMENT:
        requested |= SERVER_MANAGEMENT_BITS
    return str(requested)


def build_install_url(
    org: Organization,
    user_pk: int,
    params: InstallParams,
    tier: InstallTier = InstallTier.BASE,
    preserved: int = 0,
) -> str:
    state = signing.dumps(
        {"org": org.pk, "user": user_pk, "tier": tier.value}, salt=STATE_SALT
    )
    query: dict[str, str] = {
        "client_id": params["app_id"],
        "scope": " ".join(params["scopes"]),
        "permissions": tier_permissions(params, tier, preserved),
        "response_type": "code",
        "redirect_uri": callback_url(),
        "state": state,
    }
    if org.discord_server_id:
        query["guild_id"] = org.discord_server_id
        if tier == InstallTier.SERVER_MANAGEMENT:
            query["disable_guild_select"] = "true"
    return f"https://discord.com/oauth2/authorize?{urlencode(query)}"


def bot_guild_name(guild_id: str) -> str | None:
    cache_key = f"discord_bot_guild_name_{guild_id}"
    cached: str | None = cache.get(cache_key)
    if cached is not None:
        return cached
    guild = fetch_bot_guild(guild_id)
    name: str | None = guild.get("name") if guild else None
    if name:
        cache.set(cache_key, name, timeout=BOT_ACCESS_CACHE_TTL)
    return name


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def check_discord_bot_status(request: Request, pk: int) -> JsonResponse:
    """Whether the DraftForge bot can see the org's Discord server, and its name."""
    org = get_object_or_404(Organization, pk=pk)
    if not has_org_staff_access(request.user, org):
        return JsonResponse({"error": "Permission denied"}, status=403)
    if not org.discord_server_id:
        status = DiscordBotStatus(has_bot=False, reason="no_server_configured")
    else:
        has_bot = check_bot_guild_access(org.discord_server_id)
        status = DiscordBotStatus(
            has_bot=has_bot,
            guild_name=bot_guild_name(org.discord_server_id) if has_bot else None,
        )
    return JsonResponse(status.model_dump(mode="json"))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def discord_install_link(request: Request, pk: int) -> JsonResponse:
    org = get_object_or_404(Organization, pk=pk)
    try:
        tier = InstallTier(request.GET.get("tier", InstallTier.BASE.value))
    except ValueError:
        return JsonResponse(
            {"error": "Unknown install tier.", "code": "invalid_tier"}, status=400
        )
    if not has_org_admin_access(request.user, org):
        return JsonResponse(
            {"error": "Only organization admins can connect Discord."}, status=403
        )
    if tier == InstallTier.SERVER_MANAGEMENT and not is_org_roster_admin(
        request.user, org
    ):
        return JsonResponse(
            {
                "error": "Only the organization's owner and admins can grant "
                "server management.",
                "code": "not_permitted",
            },
            status=403,
        )
    params = install_params()
    if params is None:
        return JsonResponse(
            {"error": "Discord is unavailable right now. Try again shortly."},
            status=503,
        )
    if discord_api.install_client_secret(params["app_id"]) is None:
        return JsonResponse(
            {
                "error": "Discord bot OAuth credentials are not configured for this "
                "application. Configure DISCORD_BOT_CLIENT_SECRET or use matching "
                "login application credentials.",
                "code": "install_configuration",
            },
            status=503,
        )
    preserved = integration_role_bits(org.discord_server_id)
    link = DiscordInstallLink(
        url=build_install_url(org, request.user.pk, params, tier, preserved)
    )
    return JsonResponse(link.model_dump(mode="json"))


def _redirect(
    org_pk: int | None,
    error: DiscordConnectError | None = None,
    tier: InstallTier = InstallTier.BASE,
) -> HttpResponseRedirect:
    if org_pk is None:
        return HttpResponseRedirect(
            f"/organizations?{urlencode({'discord': 'error', 'reason': error})}"
        )
    query: dict[str, str] = {"settings": "discord"}
    if error is None:
        query["discord"] = "connected"
        if tier != InstallTier.BASE:
            query["tier"] = tier.value
    else:
        query["discord"] = "error"
        query["reason"] = error.value
    return HttpResponseRedirect(f"/organizations/{org_pk}?{urlencode(query)}")


def _state_tier(state: dict[str, Any]) -> InstallTier:
    try:
        return InstallTier(state.get("tier", InstallTier.BASE.value))
    except ValueError:
        return InstallTier.BASE


def _exchanged_guild_id(code: str) -> str | None:
    params = install_params()
    if not code or params is None:
        return None
    result = discord_api.exchange_install_code(code, callback_url(), params["app_id"])
    if isinstance(result, discord_api.Err):
        log.warning(
            "install_exchange_failed",
            system="discord",
            subsystem="install",
            error=result.code.value,
            http_status=result.http_status,
        )
        return None
    token_response = result.value
    guild = token_response.get("guild") if isinstance(token_response, dict) else None
    guild_id = guild.get("id") if isinstance(guild, dict) else None
    if not isinstance(guild_id, str) or not GUILD_ID_RE.match(guild_id):
        return None
    return guild_id


def _bind_management(
    org: Organization, user: CustomUser, guild_id: str, tier: InstallTier
) -> bool:
    row = (
        DiscordServerManagement.objects.select_for_update()
        .filter(organization=org)
        .first()
    )
    if row is None:
        if tier != InstallTier.SERVER_MANAGEMENT:
            return False
        row = DiscordServerManagement.objects.create(organization=org)
    if row.guild_id and row.guild_id != guild_id:
        switch_management_guild(row, guild_id, reason="guild_switch", actor=user)
    DiscordServerManagement.objects.filter(pk=row.pk).update(
        guild_id=guild_id,
        verified_at=timezone.now(),
        verified_by=user,
        updated_by=user,
        updated_at=timezone.now(),
    )
    OrgLog.objects.create(
        organization=org,
        actor=user,
        action="discord_management_verified",
        details={"guild_id": guild_id, "tier": tier.value},
    )
    return True


@require_GET
def discord_install_callback(request: HttpRequest) -> HttpResponseRedirect:
    """Discord redirects here after the bot is added (or the prompt is cancelled)."""
    try:
        state: dict[str, Any] = signing.loads(
            request.GET.get("state", ""), salt=STATE_SALT, max_age=STATE_MAX_AGE_S
        )
        org_pk = int(state["org"])
        user_pk = int(state["user"])
        tier = _state_tier(state)
    except (signing.BadSignature, KeyError, TypeError, ValueError, AttributeError):
        return _redirect(None, DiscordConnectError.EXPIRED)

    if request.GET.get("error"):
        return _redirect(org_pk, DiscordConnectError.CANCELLED)

    org = Organization.objects.filter(pk=org_pk).first()
    if (
        org is None
        or not request.user.is_authenticated
        or request.user.pk != user_pk
        or not has_org_admin_access(request.user, org)
    ):
        return _redirect(org_pk, DiscordConnectError.FORBIDDEN)
    if tier == InstallTier.SERVER_MANAGEMENT and not is_org_roster_admin(
        request.user, org
    ):
        return _redirect(org_pk, DiscordConnectError.FORBIDDEN)

    query_guild_id = request.GET.get("guild_id", "")
    if query_guild_id and not GUILD_ID_RE.match(query_guild_id):
        return _redirect(org_pk, DiscordConnectError.INVALID_SERVER)

    guild_id = _exchanged_guild_id(request.GET.get("code", ""))
    if guild_id is None:
        return _redirect(org_pk, DiscordConnectError.EXCHANGE_FAILED)
    if query_guild_id and query_guild_id != guild_id:
        log.warning(
            "install_guild_mismatch",
            system="discord",
            subsystem="install",
            org_id=org_pk,
            guild_id=guild_id,
            query_guild_id=query_guild_id,
        )
        return _redirect(org_pk, DiscordConnectError.INVALID_SERVER)
    if (
        tier == InstallTier.SERVER_MANAGEMENT
        and org.discord_server_id
        and org.discord_server_id != guild_id
    ):
        log.warning(
            "install_management_server_mismatch",
            system="discord",
            subsystem="install",
            org_id=org_pk,
            guild_id=guild_id,
            configured_guild_id=org.discord_server_id,
        )
        return _redirect(org_pk, DiscordConnectError.SERVER_MISMATCH)

    if fetch_bot_guild(guild_id) is None:
        log.warning(
            "install_bot_missing",
            system="discord",
            subsystem="install",
            org_id=org_pk,
            guild_id=guild_id,
        )
        return _redirect(org_pk, DiscordConnectError.BOT_MISSING)

    with transaction.atomic():
        org = Organization.objects.select_for_update().get(pk=org_pk)
        if not has_org_admin_access(request.user, org):
            return _redirect(org_pk, DiscordConnectError.FORBIDDEN)
        roster_admin = is_org_roster_admin(request.user, org)
        if tier == InstallTier.SERVER_MANAGEMENT:
            if not roster_admin:
                return _redirect(org_pk, DiscordConnectError.FORBIDDEN)
            if org.discord_server_id and org.discord_server_id != guild_id:
                return _redirect(org_pk, DiscordConnectError.SERVER_MISMATCH)
        previous = org.discord_server_id
        verified = roster_admin and _bind_management(org, request.user, guild_id, tier)
        set_linked_guild(org, guild_id=guild_id)
    cache.delete_many(
        [bot_access_cache_key(guild_id), f"discord_bot_guild_name_{guild_id}"]
    )
    invalidate_guild_snapshots(guild_id)
    log.info(
        "install_connected",
        system="discord",
        subsystem="install",
        org_id=org_pk,
        guild_id=guild_id,
        previous_guild_id=previous,
        user_id=user_pk,
        tier=tier.value,
        management_verified=verified,
    )
    return _redirect(org_pk, tier=tier)
