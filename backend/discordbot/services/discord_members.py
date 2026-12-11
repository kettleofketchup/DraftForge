"""Celery-safe helper for fetching cached Discord guild members.

Lives in its own module (instead of inside `discordbot.services.users`)
because `users.py` is a DRF views module — its top-level imports pull in
`app.models`, `social_django.models`, cacheops decorators, etc. Loading
those modules touches `connections['default']`, which on the Celery
worker hits `settings_celery.DATABASES = {}` and raises
`ImproperlyConfigured`. The `refresh_avatars_batched` task needs this
helper but must NOT pull in the ORM-heavy DRF module.

Keep this module's imports limited to `requests`, `time`, stdlib typing,
`django.core.cache`, `django.conf.settings` and `telemetry.logging`.
"""

import time
from collections.abc import Iterable
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from telemetry.logging import get_logger

log = get_logger(__name__)

# Cache architecture for guild members:
#
#   `discord_members_<guild_id>` — full member list per guild, paginated
#   from Discord and cached for DISCORD_MEMBER_CACHE_TTL_S (1 hour).
#
# The cache is per process backend: Daphne uses the Redis default cache,
# celery workers (config.settings_celery, no CACHES) use process-local
# LocMem, so the two never share entries. Callers:
#   1. Admin member search / add-to-tournament (Daphne) — admins searching
#      a Discord member who joined recently force a refresh via the
#      `refresh_discord_members` endpoint (5-min cooldown).
#   2. Daily avatar refresh — the `refresh_avatars_batched` Celery task
#      fetches through this helper in the worker; its LocMem entry only
#      saves repeat fetches within that worker process.
#   3. Discord name sync — the worker task always refetches and never
#      writes the cache.
DISCORD_MEMBER_CACHE_TTL_S = 60 * 60  # 1 hour

# Per-request bound for Discord REST calls. Without one, a request whose TCP
# handshake is dropped (filtered egress) blocks its caller indefinitely.
DISCORD_HTTP_TIMEOUT_S = 10

DISCORD_MAX_RETRY_AFTER_S = 10.0


# Single-member role lookups for members-only signups.
MEMBER_ROLES_CACHE_TTL_S = 5 * 60
# Short, so someone who joins after a refusal can retry soon.
NOT_IN_GUILD_CACHE_TTL_S = 30
# Below Discord's 3 s interaction window: button callbacks can't defer.
MEMBER_LOOKUP_TIMEOUT_S = 1.5
UNKNOWN_MEMBER_CODE = 10007


class DiscordMembersFetchError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class GuildMemberRoles:
    in_guild: bool
    role_ids: frozenset[str]


def _member_roles_key(guild_id: str, discord_id: str) -> str:
    return f"discord_member_roles_{guild_id}_{discord_id}"


def remember_member_roles(
    guild_id: str, discord_id: str, role_ids: Iterable[str]
) -> GuildMemberRoles:
    """Cache roles the gateway just reported for this member."""
    roles = GuildMemberRoles(True, frozenset(str(r) for r in role_ids))
    _store_member_roles(guild_id, discord_id, roles)
    return roles


def _store_member_roles(
    guild_id: str, discord_id: str, roles: GuildMemberRoles
) -> None:
    cache.set(
        _member_roles_key(guild_id, discord_id),
        {"in_guild": roles.in_guild, "role_ids": sorted(roles.role_ids)},
        timeout=(
            MEMBER_ROLES_CACHE_TTL_S if roles.in_guild else NOT_IN_GUILD_CACHE_TTL_S
        ),
    )


def _cached_member_roles(guild_id: str, discord_id: str) -> GuildMemberRoles | None:
    cached = cache.get(_member_roles_key(guild_id, discord_id))
    if not isinstance(cached, dict):
        return None
    return GuildMemberRoles(
        bool(cached.get("in_guild")), frozenset(cached.get("role_ids") or ())
    )


def _listed_member_roles(guild_id: str, discord_id: str) -> GuildMemberRoles | None:
    for member in cache.get(f"discord_members_{guild_id}") or ():
        user = member.get("user") or {}
        if str(user.get("id")) == discord_id:
            return GuildMemberRoles(
                True, frozenset(str(r) for r in member.get("roles") or ())
            )
    return None


def _error_code(response: requests.Response) -> int | None:
    try:
        body = response.json()
    except ValueError:
        return None
    return body.get("code") if isinstance(body, dict) else None


def _fetch_member_roles(guild_id: str, discord_id: str) -> GuildMemberRoles:
    bot_token = settings.DISCORD_BOT_TOKEN
    if not bot_token:
        raise DiscordMembersFetchError("Discord bot token not configured")
    try:
        response = requests.get(
            f"{settings.DISCORD_API_BASE_URL}/guilds/{guild_id}/members/{discord_id}",
            headers={"Authorization": f"Bot {bot_token}"},
            timeout=MEMBER_LOOKUP_TIMEOUT_S,
        )
    except requests.exceptions.RequestException as e:
        raise DiscordMembersFetchError(f"Discord API error: {e}") from e
    if response.status_code == 404 and _error_code(response) == UNKNOWN_MEMBER_CODE:
        return GuildMemberRoles(False, frozenset())
    if response.status_code != 200:
        raise DiscordMembersFetchError(f"Discord API status {response.status_code}")
    try:
        body = response.json()
        roles = body.get("roles") or []
    except (ValueError, AttributeError) as e:
        raise DiscordMembersFetchError(f"Discord API error: {e}") from e
    return GuildMemberRoles(True, frozenset(str(r) for r in roles))


def get_member_role_ids(
    guild_id: str, discord_id: str, *, network: bool = True
) -> GuildMemberRoles | None:
    """One member's guild presence and roles, or None when Discord can't say.

    Cached for MEMBER_ROLES_CACHE_TTL_S; on a failed lookup (or with
    ``network=False``) falls back to the cached guild member list. Never
    sleeps on a rate limit.
    """
    guild_id, discord_id = str(guild_id), str(discord_id)
    cached = _cached_member_roles(guild_id, discord_id)
    if cached is not None:
        return cached
    if not network:
        return _listed_member_roles(guild_id, discord_id)
    try:
        roles = _fetch_member_roles(guild_id, discord_id)
    except DiscordMembersFetchError as e:
        log.warning(
            "discord_member_lookup_failed",
            system="discord",
            subsystem="members",
            guild_id=guild_id,
            discord_user_id=discord_id,
            error=str(e),
        )
        return _listed_member_roles(guild_id, discord_id)
    _store_member_roles(guild_id, discord_id, roles)
    return roles


def _retry_after_s(response: requests.Response) -> float | None:
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict) and body.get("retry_after") is not None:
        try:
            return float(body["retry_after"])
        except (TypeError, ValueError):
            pass
    header = response.headers.get("Retry-After")
    if header is None:
        return None
    try:
        return float(header)
    except ValueError:
        return None


def _get_page(
    url: str, headers: dict[str, str], params: dict[str, int | str], guild_id: str
) -> list[dict]:
    retried = False
    while True:
        try:
            response = requests.get(
                url, headers=headers, params=params, timeout=DISCORD_HTTP_TIMEOUT_S
            )
        except requests.exceptions.RequestException as e:
            raise DiscordMembersFetchError(f"Discord API error: {e}") from e

        if response.status_code == 429:
            wait_s = _retry_after_s(response)
            if retried or wait_s is None or wait_s > DISCORD_MAX_RETRY_AFTER_S:
                raise DiscordMembersFetchError(
                    f"Discord API rate limited (retry_after={wait_s})"
                )
            log.warning(
                "discord_members_rate_limited",
                system="discord",
                subsystem="members",
                guild_id=guild_id,
                retry_after_s=wait_s,
            )
            time.sleep(wait_s)
            retried = True
            continue

        try:
            response.raise_for_status()
            return response.json()
        except (requests.exceptions.RequestException, ValueError) as e:
            raise DiscordMembersFetchError(f"Discord API error: {e}") from e


def get_discord_members_data(
    guild_id: str | None = None,
    *,
    force: bool = False,
    write_cache: bool = True,
) -> list[dict]:
    """Get Discord guild members as a raw list (cache-backed).

    `force=True` skips the cache read; `write_cache=False` skips the cache
    write. Beat name syncs pass `write_cache=False`, so the admin search
    cache refreshes only through `refresh_discord_members`.

    A 429 is retried once when Retry-After is at most
    DISCORD_MAX_RETRY_AFTER_S. Any page failure raises
    DiscordMembersFetchError and nothing is cached.
    """
    if guild_id is None:
        guild_id = settings.DISCORD_GUILD_ID
    bot_token = settings.DISCORD_BOT_TOKEN
    # Skip if Discord bot token is not configured (e.g., in CI): the request
    # can only fail, and an empty result is not cached.
    if not bot_token:
        return []

    cache_key = f"discord_members_{guild_id}"
    if not force:
        cached_members = cache.get(cache_key)
        if cached_members:
            return cached_members

    url = f"{settings.DISCORD_API_BASE_URL}/guilds/{guild_id}/members"
    headers = {"Authorization": f"Bot {bot_token}"}
    after: str | None = None
    limit = 1000
    members: list[dict] = []

    while True:
        params: dict[str, int | str] = {"limit": limit}
        if after:
            params["after"] = after

        page = _get_page(url, headers, params, str(guild_id))
        if not page:
            break
        after = page[-1]["user"]["id"]
        members.extend(page)
        if len(page) < limit:
            break

    if write_cache:
        cache.set(cache_key, members, timeout=DISCORD_MEMBER_CACHE_TTL_S)
    return members
