"""Celery-safe Discord REST client for server management writes.

Imports stay limited to `requests`, `time`, the standard library,
`django.conf.settings`, `telemetry.logging`, `discordbot.rate_limit`,
the server-management fake source and the `discord_members` HTTP constants.
"""

import math
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import quote

import requests
from django.conf import settings

from discordbot import rate_limit
from discordbot.server_management import fake
from discordbot.services.discord_members import (
    DISCORD_HTTP_TIMEOUT_S,
    DISCORD_MAX_RETRY_AFTER_S,
)
from telemetry.logging import get_logger

log = get_logger(__name__)

MAX_RETRIES = 3
MEMBER_PAGE_LIMIT = 1000
_AUDIT_REASON_MAX = 512
_AUDIT_SAFE = " :()-_,./'"


class DiscordWriteError(StrEnum):
    auth = "auth"
    missing_permissions = "missing_permissions"
    missing_access = "missing_access"
    not_found = "not_found"
    not_in_voice = "not_in_voice"
    not_in_guild = "not_in_guild"
    bot_missing = "bot_missing"
    guild_channel_limit = "guild_channel_limit"
    guild_role_limit = "guild_role_limit"
    category_full = "category_full"
    rate_limited = "rate_limited"
    http_error = "http_error"


@dataclass(frozen=True)
class Ok[T]:
    value: T


@dataclass(frozen=True)
class Err:
    code: DiscordWriteError
    http_status: int | None = None
    discord_code: int | None = None
    retry_after: float | None = None


type Result[T] = Ok[T] | Err

_CODE_MAP: dict[int, DiscordWriteError] = {
    50013: DiscordWriteError.missing_permissions,
    50001: DiscordWriteError.missing_access,
    10065: DiscordWriteError.not_in_voice,
    10007: DiscordWriteError.not_in_guild,
    10004: DiscordWriteError.bot_missing,
    40032: DiscordWriteError.not_in_voice,
    30013: DiscordWriteError.guild_channel_limit,
    30005: DiscordWriteError.guild_role_limit,
}
_NOT_FOUND_CODES = frozenset({10003, 10011, 10013})


def _body(response: requests.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _discord_code(body: Any) -> int | None:
    code = body.get("code") if isinstance(body, dict) else None
    return code if isinstance(code, int) and not isinstance(code, bool) else None


def _retry_after(response: requests.Response, body: Any) -> float:
    candidates = [
        body.get("retry_after") if isinstance(body, dict) else None,
        response.headers.get("Retry-After"),
    ]
    for value in candidates:
        if value is None or isinstance(value, bool):
            continue
        try:
            delay = float(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(delay) and delay >= 0:
            return delay
    return 1.0


def _names_category_limit(body: Any) -> bool:
    errors = repr(body.get("errors")).lower() if isinstance(body, dict) else ""
    return "channel_parent_max_channels" in errors or (
        "parent_id" in errors and "maximum" in errors
    )


def _error_code(status: int, code: int | None, body: Any) -> DiscordWriteError:
    if status == 401:
        return DiscordWriteError.auth
    if code in _CODE_MAP:
        return _CODE_MAP[code]
    if code == 50035 and _names_category_limit(body):
        return DiscordWriteError.category_full
    if status == 404 or code in _NOT_FOUND_CODES:
        return DiscordWriteError.not_found
    return DiscordWriteError.http_error


def _result(method: str, path: str, status: int, body: Any) -> Result[Any]:
    if 200 <= status < 300:
        return Ok(body)
    code = _discord_code(body)
    error = _error_code(status, code, body)
    log.warning(
        "dsm_request_failed",
        system="discord",
        subsystem="server_management",
        method=method,
        path=path,
        http_status=status,
        discord_code=code,
        error=error.value,
    )
    return Err(error, status, code, None)


def _send(
    method: str,
    path: str,
    *,
    headers: dict[str, str],
    json: dict[str, Any] | None = None,
    params: dict[str, str | int] | None = None,
    data: dict[str, str] | None = None,
) -> Result[Any]:
    url = f"{settings.DISCORD_API_BASE_URL}{path}"
    for attempt in range(MAX_RETRIES + 1):
        try:
            rate_limit._acquire_rate_limit_token()
        except rate_limit.DiscordRateLimitTimeout:
            log.warning(
                "dsm_rate_limit_token_timeout",
                system="discord",
                subsystem="server_management",
                method=method,
                path=path,
            )
            return Err(DiscordWriteError.rate_limited)
        try:
            response = requests.request(
                method,
                url,
                headers=headers,
                json=json,
                params=params,
                data=data,
                timeout=DISCORD_HTTP_TIMEOUT_S,
            )
        except requests.RequestException as exc:
            log.warning(
                "dsm_request_error",
                system="discord",
                subsystem="server_management",
                method=method,
                path=path,
                error_type=type(exc).__name__,
            )
            return Err(DiscordWriteError.http_error)
        body = _body(response)
        if response.status_code != 429:
            return _result(method, path, response.status_code, body)
        wait = _retry_after(response, body)
        if wait > DISCORD_MAX_RETRY_AFTER_S or attempt == MAX_RETRIES:
            log.warning(
                "dsm_rate_limited",
                system="discord",
                subsystem="server_management",
                method=method,
                path=path,
                retry_after=wait,
            )
            return Err(DiscordWriteError.rate_limited, 429, _discord_code(body), wait)
        time.sleep(wait)
    raise AssertionError("unreachable")


def _request(
    method: str,
    path: str,
    *,
    json: dict[str, Any] | None = None,
    params: dict[str, str | int] | None = None,
    reason: str | None = None,
) -> Result[Any]:
    if getattr(settings, "TEST", False):
        guild_id = fake.guild_for_path(path)
        if guild_id is not None:
            status, body = fake.FakeWriteSource(guild_id).handle(
                method, path, json, params
            )
            return _result(method, path, status, body)
    token = getattr(settings, "DISCORD_BOT_TOKEN", None)
    if not token:
        log.warning(
            "dsm_bot_token_missing",
            system="discord",
            subsystem="server_management",
            method=method,
            path=path,
        )
        return Err(DiscordWriteError.auth)
    headers = {"Authorization": f"Bot {token}"}
    if json is not None:
        headers["Content-Type"] = "application/json"
    if reason:
        headers["X-Audit-Log-Reason"] = quote(
            f"DraftForge: {reason}"[:_AUDIT_REASON_MAX], safe=_AUDIT_SAFE
        )
    return _send(method, path, headers=headers, json=json, params=params)


def _none(result: Result[Any]) -> Result[None]:
    return Ok(None) if isinstance(result, Ok) else result


def create_role(g: str, name: str, reason: str) -> Result[dict[str, Any]]:
    return _request(
        "POST",
        f"/guilds/{g}/roles",
        json={"name": name, "permissions": "0", "mentionable": False, "hoist": False},
        reason=reason,
    )


def edit_role(
    g: str,
    r: str,
    *,
    name: str | None = None,
    permissions: str | None = None,
    reason: str,
) -> Result[dict[str, Any]]:
    payload: dict[str, Any] = {}
    if name is not None:
        payload["name"] = name
    if permissions is not None:
        payload["permissions"] = permissions
    return _request("PATCH", f"/guilds/{g}/roles/{r}", json=payload, reason=reason)


def delete_role(g: str, r: str, reason: str) -> Result[None]:
    return _none(_request("DELETE", f"/guilds/{g}/roles/{r}", reason=reason))


def get_guild(g: str) -> Result[dict[str, Any]]:
    return _request("GET", f"/guilds/{g}")


def get_bot_user(g: str) -> Result[dict[str, Any]]:
    if getattr(settings, "TEST", False) and (bot := fake.bot_user(g)) is not None:
        return Ok(bot)
    return _request("GET", "/users/@me")


def list_roles(g: str) -> Result[list[dict[str, Any]]]:
    return _request("GET", f"/guilds/{g}/roles")


def list_channels(g: str) -> Result[list[dict[str, Any]]]:
    return _request("GET", f"/guilds/{g}/channels")


def get_member(g: str, u: str) -> Result[dict[str, Any]]:
    return _request("GET", f"/guilds/{g}/members/{u}")


def list_members(g: str) -> Result[list[dict[str, Any]]]:
    members: list[dict[str, Any]] = []
    after: str | None = None
    while True:
        params: dict[str, str | int] = {"limit": MEMBER_PAGE_LIMIT}
        if after is not None:
            params["after"] = after
        page = _request("GET", f"/guilds/{g}/members", params=params)
        if isinstance(page, Err):
            return page
        if not isinstance(page.value, list):
            return Err(DiscordWriteError.http_error)
        members.extend(page.value)
        if len(page.value) < MEMBER_PAGE_LIMIT:
            return Ok(members)
        try:
            after = str(max(int(m["user"]["id"]) for m in page.value))
        except (KeyError, TypeError, ValueError):
            return Err(DiscordWriteError.http_error)


def add_member_role(g: str, u: str, r: str, reason: str) -> Result[None]:
    return _none(_request("PUT", f"/guilds/{g}/members/{u}/roles/{r}", reason=reason))


def remove_member_role(g: str, u: str, r: str, reason: str) -> Result[None]:
    return _none(
        _request("DELETE", f"/guilds/{g}/members/{u}/roles/{r}", reason=reason)
    )


def create_channel(
    g: str, *, name: str, type: int, parent_id: str, user_limit: int, reason: str
) -> Result[dict[str, Any]]:
    return _request(
        "POST",
        f"/guilds/{g}/channels",
        json={
            "name": name,
            "type": type,
            "parent_id": parent_id,
            "user_limit": user_limit,
        },
        reason=reason,
    )


def create_category(g: str, name: str, reason: str) -> Result[dict[str, Any]]:
    return _request(
        "POST", f"/guilds/{g}/channels", json={"name": name, "type": 4}, reason=reason
    )


def edit_channel(
    c: str,
    *,
    name: str | None = None,
    user_limit: int | None = None,
    reason: str,
) -> Result[dict[str, Any]]:
    payload: dict[str, Any] = {}
    if name is not None:
        payload["name"] = name
    if user_limit is not None:
        payload["user_limit"] = user_limit
    return _request("PATCH", f"/channels/{c}", json=payload, reason=reason)


def get_channel(c: str) -> Result[dict[str, Any]]:
    return _request("GET", f"/channels/{c}")


def delete_channel(c: str, reason: str) -> Result[None]:
    return _none(_request("DELETE", f"/channels/{c}", reason=reason))


def put_role_overwrite(
    c: str, role_id: str, allow: int, deny: int = 0, *, reason: str
) -> Result[None]:
    return _none(
        _request(
            "PUT",
            f"/channels/{c}/permissions/{role_id}",
            json={"type": 0, "allow": str(allow), "deny": str(deny)},
            reason=reason,
        )
    )


def delete_role_overwrite(c: str, role_id: str, reason: str) -> Result[None]:
    return _none(
        _request("DELETE", f"/channels/{c}/permissions/{role_id}", reason=reason)
    )


def get_voice_state(g: str, u: str) -> Result[dict[str, Any]]:
    result = _request("GET", f"/guilds/{g}/voice-states/{u}")
    if isinstance(result, Err) and result.code is DiscordWriteError.missing_access:
        return Err(
            DiscordWriteError.bot_missing,
            result.http_status,
            result.discord_code,
            result.retry_after,
        )
    return result


def clear_server_mute(g: str, u: str, reason: str) -> Result[None]:
    return _none(
        _request(
            "PATCH",
            f"/guilds/{g}/members/{u}",
            json={"mute": False, "deaf": False},
            reason=reason,
        )
    )


def move_member(g: str, u: str, channel_id: str | None, reason: str) -> Result[None]:
    return _none(
        _request(
            "PATCH",
            f"/guilds/{g}/members/{u}",
            json={"channel_id": channel_id},
            reason=reason,
        )
    )


def install_client_secret(client_id: str) -> str | None:
    dedicated = getattr(settings, "DISCORD_BOT_CLIENT_SECRET", None)
    if dedicated:
        return dedicated
    login_id = getattr(settings, "SOCIAL_AUTH_DISCORD_KEY", None)
    login_secret = getattr(settings, "SOCIAL_AUTH_DISCORD_SECRET", None)
    if client_id and login_secret and str(login_id or "") == client_id:
        return login_secret
    return None


def exchange_install_code(
    code: str, redirect_uri: str, client_id: str
) -> Result[dict[str, Any]]:
    secret = install_client_secret(client_id)
    if secret is None:
        log.warning(
            "dsm_install_exchange_unconfigured",
            system="discord",
            subsystem="server_management",
        )
        return Err(DiscordWriteError.auth)
    path = "/oauth2/token"
    try:
        response = requests.request(
            "POST",
            f"{settings.DISCORD_API_BASE_URL}{path}",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "client_id": client_id,
                "client_secret": secret,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
            },
            timeout=DISCORD_HTTP_TIMEOUT_S,
        )
    except requests.RequestException as exc:
        log.warning(
            "dsm_request_error",
            system="discord",
            subsystem="server_management",
            method="POST",
            path=path,
            error_type=type(exc).__name__,
        )
        return Err(DiscordWriteError.http_error)
    body = _body(response)
    if response.status_code == 429:
        wait = _retry_after(response, body)
        log.warning(
            "dsm_rate_limited",
            system="discord",
            subsystem="server_management",
            method="POST",
            path=path,
            retry_after=wait,
        )
        return Err(DiscordWriteError.rate_limited, 429, _discord_code(body), wait)
    return _result("POST", path, response.status_code, body)
