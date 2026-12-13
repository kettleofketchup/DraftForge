"""Authoritative Discord observations, with no Django or cache dependency."""

import hashlib
import json
import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import requests

from discordbot import membership_limits as limits
from discordbot.member_transport import (
    DISCORD_MAX_RETRY_AFTER_S,
    _retry_after_s,
    get_response,
    member_page_params,
)
from discordbot.membership_schemas import DiscordMemberPayload

DISCORD_API_BASE_URL = "https://discord.com/api/v10"


class MembershipFetchError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class AccessProof:
    bot_id: str
    guild_id: str
    checked_at: datetime


@dataclass(frozen=True)
class RosterSnapshot:
    bot_id: str
    raw_count: int
    members: list[DiscordMemberPayload]
    digest: str
    pages: int


@dataclass(frozen=True)
class Present:
    member: DiscordMemberPayload


@dataclass(frozen=True)
class Absent:
    pass


@dataclass(frozen=True)
class Unavailable:
    reason: str


MemberObservation = Present | Absent | Unavailable


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _headers(token: str) -> dict[str, str]:
    if not token:
        raise MembershipFetchError("bot_unavailable")
    return {"Authorization": f"Bot {token}"}


def _get(
    path: str,
    headers: dict[str, str],
    params: dict[str, int | str] | None = None,
    *,
    timeout: float = limits.PAGE_TIMEOUT_S,
) -> requests.Response:
    try:
        return get_response(
            f"{DISCORD_API_BASE_URL}{path}", headers, params, timeout=timeout
        )
    except requests.RequestException as exc:
        raise MembershipFetchError("fetch_failed") from exc


def _json(response: requests.Response) -> Any:
    try:
        return response.json()
    except ValueError as exc:
        raise MembershipFetchError("fetch_failed") from exc


def _status_reason(response: requests.Response, *, guild_verified: bool = False) -> str:
    if response.status_code == 401:
        return "bot_unavailable"
    if response.status_code == 429:
        return "rate_limited"
    if response.status_code in (403, 404):
        try:
            body = _json(response)
        except MembershipFetchError:
            body = None
        if guild_verified and isinstance(body, dict) and body.get("code") == 50001:
            return "members_intent_required"
        return "missing_access"
    return "fetch_failed"


def _snowflake(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9]{17,20}", value) is not None


def _verify_access(
    guild_id: str,
    wall_clock: Callable[[], datetime],
    get: Callable[[str], requests.Response],
) -> AccessProof:
    identity = get("/users/@me")
    if identity.status_code != 200:
        raise MembershipFetchError(_status_reason(identity))
    bot = _json(identity)
    if (
        not isinstance(bot, dict)
        or not _snowflake(bot.get("id"))
        or bot.get("bot") is not True
    ):
        raise MembershipFetchError("bot_unavailable")
    guild_response = get(f"/guilds/{guild_id}")
    if guild_response.status_code != 200:
        raise MembershipFetchError(_status_reason(guild_response))
    guild = _json(guild_response)
    if not isinstance(guild, dict) or guild.get("id") != guild_id:
        raise MembershipFetchError("missing_access")
    checked_at = wall_clock()
    if checked_at.tzinfo is None or checked_at.utcoffset() is None:
        raise ValueError("wall_clock must return an aware datetime")
    return AccessProof(
        bot_id=bot["id"], guild_id=guild_id, checked_at=checked_at.astimezone(UTC)
    )


def verify_guild_access(
    guild_id: str,
    *,
    token: str,
    wall_clock: Callable[[], datetime] = _utc_now,
) -> AccessProof:
    headers = _headers(token)
    return _verify_access(guild_id, wall_clock, lambda path: _get(path, headers))


def _member(raw: Any) -> DiscordMemberPayload:
    if not isinstance(raw, dict) or not isinstance(raw.get("user"), dict):
        raise MembershipFetchError("invalid_roster")
    user = raw["user"]
    if type(user.get("bot", False)) is not bool:
        raise MembershipFetchError("invalid_roster")
    try:
        return DiscordMemberPayload.model_validate(
            {
                "discord_id": user.get("id"),
                "username": user.get("username"),
                "global_name": user.get("global_name"),
                "avatar": user.get("avatar"),
                "nick": raw.get("nick"),
                "bot": user.get("bot", False),
            },
            strict=True,
        )
    except ValueError as exc:
        raise MembershipFetchError("invalid_roster") from exc


def roster_digest(members: list[DiscordMemberPayload]) -> str:
    rows = [
        [m.discord_id, m.username, m.nick]
        for m in sorted(members, key=lambda m: m.discord_id)
    ]
    encoded = json.dumps(rows, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def fetch_roster_strict(
    guild_id: str, *, token: str, clock: Callable[[], float] = time.monotonic
) -> RosterSnapshot:
    headers = _headers(token)
    started = clock()

    def remaining() -> float:
        budget = limits.FETCH_BUDGET_S - (clock() - started)
        if budget <= 0:
            raise MembershipFetchError("repair_incomplete")
        return budget

    def get(path: str, params: dict[str, int | str] | None = None) -> requests.Response:
        reply = _get(
            path, headers, params, timeout=min(limits.PAGE_TIMEOUT_S, remaining())
        )
        remaining()
        return reply

    proof = _verify_access(guild_id, _utc_now, get)
    pages = 0
    raw_count = 0
    members: list[DiscordMemberPayload] = []
    seen: set[str] = set()
    bot_present = False
    after: str | None = None
    while True:
        remaining()
        if pages >= limits.MAX_PAGES:
            raise MembershipFetchError("repair_incomplete")
        params = member_page_params(after, limits.PAGE_SIZE)
        response = get(f"/guilds/{guild_id}/members", params)
        if response.status_code == 429:
            wait = _retry_after_s(response)
            if (
                wait is None
                or not math.isfinite(wait)
                or wait < 0
                or wait > DISCORD_MAX_RETRY_AFTER_S
            ):
                raise MembershipFetchError("rate_limited")
            if wait >= remaining():
                raise MembershipFetchError("repair_incomplete")
            time.sleep(wait)
            response = get(f"/guilds/{guild_id}/members", params)
        if response.status_code != 200:
            raise MembershipFetchError(_status_reason(response, guild_verified=True))
        page = _json(response)
        if not isinstance(page, list) or len(page) > limits.PAGE_SIZE:
            raise MembershipFetchError("invalid_roster")
        pages += 1
        raw_count += len(page)
        if raw_count > limits.MAX_RAW_MEMBERS:
            raise MembershipFetchError("repair_incomplete")
        for raw in page:
            payload = _member(raw)
            if payload.discord_id in seen or (
                after is not None and int(payload.discord_id) <= int(after)
            ):
                raise MembershipFetchError("invalid_roster")
            seen.add(payload.discord_id)
            if payload.discord_id == proof.bot_id:
                if not payload.bot:
                    raise MembershipFetchError("invalid_roster")
                bot_present = True
            if not payload.bot:
                members.append(payload)
        remaining()
        if len(page) < limits.PAGE_SIZE:
            break
        after = page[-1]["user"]["id"]
        if int(after) != max(int(raw["user"]["id"]) for raw in page):
            raise MembershipFetchError("invalid_roster")
    if not bot_present:
        raise MembershipFetchError("invalid_roster")
    digest = roster_digest(members)
    remaining()
    return RosterSnapshot(proof.bot_id, raw_count, members, digest, pages)


def fetch_member(guild_id: str, discord_id: str, *, token: str) -> MemberObservation:
    try:
        response = _get(f"/guilds/{guild_id}/members/{discord_id}", _headers(token))
        if response.status_code == 404:
            body = _json(response)
            if isinstance(body, dict) and body.get("code") == 10007:
                return Absent()
        if response.status_code != 200:
            return Unavailable(_status_reason(response))
        payload = _member(_json(response))
        if payload.discord_id != discord_id:
            return Unavailable("invalid_roster")
        return Present(payload)
    except MembershipFetchError as exc:
        return Unavailable(exc.code)
