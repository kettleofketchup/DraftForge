import math
import time
from typing import Any

from django.core.cache import cache
from pydantic import BaseModel, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from discordbot.server_management.authority import GuildReadError
from discordbot.server_management.constants import CATEGORY_CAP
from discordbot.server_management.discord_api import DiscordWriteError, Err
from discordbot.server_management.schemas import (
    ServerManagementError,
    ServerManagementErrorCode,
)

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
