"""Test-stack stand-in for the server-management Discord REST calls.

Inert unless ``settings.TEST`` is on and a scenario is armed for the guild.
Keep imports celery-safe: no models.
"""

import re
from collections.abc import Callable
from typing import Any

from django.core.cache import cache

FAKE_TTL_S = 60 * 60
_FIRST_ID = 900000000000000000

_GUILD_PATH = re.compile(r"^/guilds/(\d+)(?:/|$)")
_CHANNEL_PATH = re.compile(r"^/channels/(\d+)(?:/|$)")

type Scenario = dict[str, Any]
type FakeResponse = tuple[int, Any]


def _guild_key(guild_id: str) -> str:
    return f"dsm_fake_guild:{guild_id}"


def _writes_key(guild_id: str) -> str:
    return f"dsm_fake_writes:{guild_id}"


def _channel_key(channel_id: str) -> str:
    return f"dsm_fake_channel:{channel_id}"


def arm_fake_guild(guild_id: str, scenario: Scenario) -> None:
    armed: Scenario = {
        "roles": [],
        "channels": [],
        "members": [],
        "voice_states": {},
        "errors": {},
        "next_id": _FIRST_ID,
        **scenario,
    }
    for channel in armed["channels"]:
        channel.setdefault("guild_id", guild_id)
        channel.setdefault("permission_overwrites", [])
        cache.set(_channel_key(str(channel["id"])), guild_id, FAKE_TTL_S)
    cache.set(_guild_key(guild_id), armed, FAKE_TTL_S)
    cache.set(_writes_key(guild_id), [], FAKE_TTL_S)


def disarm_fake_guild(guild_id: str) -> None:
    scenario = cache.get(_guild_key(guild_id))
    if scenario:
        cache.delete_many([_channel_key(str(c["id"])) for c in scenario["channels"]])
    cache.delete_many([_guild_key(guild_id), _writes_key(guild_id)])


def fake_writes(guild_id: str) -> list[dict[str, Any]]:
    return cache.get(_writes_key(guild_id)) or []


def bot_user(guild_id: str) -> dict[str, Any] | None:
    scenario = cache.get(_guild_key(guild_id))
    if not scenario or not scenario.get("bot_id"):
        return None
    return {"id": str(scenario["bot_id"]), "bot": True}


def guild_for_path(path: str) -> str | None:
    if match := _GUILD_PATH.match(path):
        guild_id = match.group(1)
        return guild_id if cache.get(_guild_key(guild_id)) is not None else None
    if match := _CHANNEL_PATH.match(path):
        guild_id = cache.get(_channel_key(match.group(1)))
        if guild_id and cache.get(_guild_key(guild_id)) is not None:
            return guild_id
    return None


def _unknown(code: int) -> FakeResponse:
    return 404, {"code": code, "message": "Unknown"}


def _find(items: list[dict[str, Any]], item_id: str) -> dict[str, Any] | None:
    return next((i for i in items if str(i["id"]) == item_id), None)


def _member(scenario: Scenario, user_id: str) -> dict[str, Any] | None:
    return next(
        (m for m in scenario["members"] if str(m["user"]["id"]) == user_id), None
    )


class FakeWriteSource:
    def __init__(self, guild_id: str) -> None:
        self.guild_id: str = guild_id

    def handle(
        self,
        method: str,
        path: str,
        json: dict[str, Any] | None,
        params: dict[str, str | int] | None,
    ) -> FakeResponse:
        scenario: Scenario = cache.get(_guild_key(self.guild_id))
        if method != "GET":
            writes = fake_writes(self.guild_id)
            writes.append({"method": method, "path": path, "json": json})
            cache.set(_writes_key(self.guild_id), writes, FAKE_TTL_S)
        injected = scenario["errors"].get(f"{method} {path}")
        if injected is not None:
            return int(injected[0]), injected[1]
        for pattern, verb, handler in self._routes():
            match = re.fullmatch(pattern, path)
            if match and verb == method:
                response = handler(scenario, *match.groups(), json or {}, params or {})
                cache.set(_guild_key(self.guild_id), scenario, FAKE_TTL_S)
                return response
        return _unknown(0)

    def _routes(
        self,
    ) -> list[tuple[str, str, Callable[..., FakeResponse]]]:
        g = r"/guilds/\d+"
        return [
            (g, "GET", self._get_guild),
            (rf"{g}/roles", "GET", self._list_roles),
            (rf"{g}/roles", "POST", self._create_role),
            (rf"{g}/roles/(\d+)", "PATCH", self._edit_role),
            (rf"{g}/roles/(\d+)", "DELETE", self._delete_role),
            (rf"{g}/channels", "GET", self._list_channels),
            (rf"{g}/channels", "POST", self._create_channel),
            (r"/channels/(\d+)", "GET", self._get_channel),
            (r"/channels/(\d+)", "PATCH", self._edit_channel),
            (r"/channels/(\d+)", "DELETE", self._delete_channel),
            (r"/channels/(\d+)/permissions/(\d+)", "PUT", self._put_overwrite),
            (r"/channels/(\d+)/permissions/(\d+)", "DELETE", self._delete_overwrite),
            (rf"{g}/members", "GET", self._list_members),
            (rf"{g}/members/(\d+)", "GET", self._get_member),
            (rf"{g}/members/(\d+)", "PATCH", self._patch_member),
            (rf"{g}/members/(\d+)/roles/(\d+)", "PUT", self._add_member_role),
            (rf"{g}/members/(\d+)/roles/(\d+)", "DELETE", self._remove_member_role),
            (rf"{g}/voice-states/(\d+)", "GET", self._voice_state),
        ]

    def _next_id(self, scenario: Scenario) -> str:
        scenario["next_id"] += 1
        return str(scenario["next_id"])

    def _get_guild(self, scenario: Scenario, *_: Any) -> FakeResponse:
        return 200, {
            "id": self.guild_id,
            "owner_id": str(scenario.get("owner_id", "")),
            "roles": scenario["roles"],
        }

    def _list_roles(self, scenario: Scenario, *_: Any) -> FakeResponse:
        return 200, scenario["roles"]

    def _create_role(
        self, scenario: Scenario, body: dict[str, Any], _: Any
    ) -> FakeResponse:
        role = {
            "id": self._next_id(scenario),
            "name": body.get("name", "new role"),
            "permissions": body.get("permissions", "0"),
            "mentionable": body.get("mentionable", False),
            "hoist": body.get("hoist", False),
            "managed": False,
            "position": 1,
        }
        scenario["roles"].append(role)
        return 200, role

    def _edit_role(
        self, scenario: Scenario, role_id: str, body: dict[str, Any], _: Any
    ) -> FakeResponse:
        role = _find(scenario["roles"], role_id)
        if role is None:
            return _unknown(10011)
        role.update(body)
        return 200, role

    def _delete_role(self, scenario: Scenario, role_id: str, *_: Any) -> FakeResponse:
        role = _find(scenario["roles"], role_id)
        if role is None:
            return _unknown(10011)
        scenario["roles"].remove(role)
        for member in scenario["members"]:
            member["roles"] = [r for r in member.get("roles", []) if r != role_id]
        return 204, None

    def _list_channels(self, scenario: Scenario, *_: Any) -> FakeResponse:
        return 200, scenario["channels"]

    def _create_channel(
        self, scenario: Scenario, body: dict[str, Any], _: Any
    ) -> FakeResponse:
        parent = _find(scenario["channels"], str(body.get("parent_id")))
        channel = {
            "id": self._next_id(scenario),
            "guild_id": self.guild_id,
            "type": body.get("type", 2),
            "name": body.get("name", ""),
            "parent_id": body.get("parent_id"),
            "user_limit": body.get("user_limit", 0),
            "permission_overwrites": [
                dict(o) for o in (parent or {}).get("permission_overwrites", [])
            ],
        }
        scenario["channels"].append(channel)
        cache.set(_channel_key(channel["id"]), self.guild_id, FAKE_TTL_S)
        return 201, channel

    def _get_channel(
        self, scenario: Scenario, channel_id: str, *_: Any
    ) -> FakeResponse:
        channel = _find(scenario["channels"], channel_id)
        return (200, channel) if channel is not None else _unknown(10003)

    def _edit_channel(
        self, scenario: Scenario, channel_id: str, body: dict[str, Any], _: Any
    ) -> FakeResponse:
        channel = _find(scenario["channels"], channel_id)
        if channel is None:
            return _unknown(10003)
        channel.update(body)
        return 200, channel

    def _delete_channel(
        self, scenario: Scenario, channel_id: str, *_: Any
    ) -> FakeResponse:
        channel = _find(scenario["channels"], channel_id)
        if channel is None:
            return _unknown(10003)
        scenario["channels"].remove(channel)
        return 200, channel

    def _put_overwrite(
        self,
        scenario: Scenario,
        channel_id: str,
        target_id: str,
        body: dict[str, Any],
        _: Any,
    ) -> FakeResponse:
        channel = _find(scenario["channels"], channel_id)
        if channel is None:
            return _unknown(10003)
        overwrites = [
            o for o in channel["permission_overwrites"] if str(o["id"]) != target_id
        ]
        overwrites.append({"id": target_id, **body})
        channel["permission_overwrites"] = overwrites
        return 204, None

    def _delete_overwrite(
        self, scenario: Scenario, channel_id: str, target_id: str, *_: Any
    ) -> FakeResponse:
        channel = _find(scenario["channels"], channel_id)
        if channel is None:
            return _unknown(10003)
        channel["permission_overwrites"] = [
            o for o in channel["permission_overwrites"] if str(o["id"]) != target_id
        ]
        return 204, None

    def _list_members(
        self, scenario: Scenario, _: Any, params: dict[str, str | int]
    ) -> FakeResponse:
        after = int(params.get("after") or 0)
        limit = int(params.get("limit") or 1)
        ordered = sorted(scenario["members"], key=lambda m: int(m["user"]["id"]))
        return 200, [m for m in ordered if int(m["user"]["id"]) > after][:limit]

    def _get_member(self, scenario: Scenario, user_id: str, *_: Any) -> FakeResponse:
        found = _member(scenario, user_id)
        return (200, found) if found is not None else _unknown(10007)

    def _patch_member(
        self, scenario: Scenario, user_id: str, body: dict[str, Any], _: Any
    ) -> FakeResponse:
        found = _member(scenario, user_id)
        if found is None:
            return _unknown(10007)
        voice_fields = {"channel_id", "mute", "deaf"} & body.keys()
        if voice_fields and user_id not in scenario["voice_states"]:
            return 400, {"code": 40032, "message": "Target user is not in voice"}
        if "channel_id" in body:
            if body["channel_id"] is None:
                del scenario["voice_states"][user_id]
            else:
                scenario["voice_states"][user_id] = body["channel_id"]
        for flag in ("mute", "deaf"):
            if flag in body:
                found[flag] = body[flag]
        return 200, found

    def _add_member_role(
        self, scenario: Scenario, user_id: str, role_id: str, *_: Any
    ) -> FakeResponse:
        found = _member(scenario, user_id)
        if found is None:
            return _unknown(10007)
        if role_id not in found.setdefault("roles", []):
            found["roles"].append(role_id)
        return 204, None

    def _remove_member_role(
        self, scenario: Scenario, user_id: str, role_id: str, *_: Any
    ) -> FakeResponse:
        found = _member(scenario, user_id)
        if found is None:
            return _unknown(10007)
        found["roles"] = [r for r in found.get("roles", []) if r != role_id]
        return 204, None

    def _voice_state(self, scenario: Scenario, user_id: str, *_: Any) -> FakeResponse:
        channel_id = scenario["voice_states"].get(user_id)
        if channel_id is not None:
            return 200, {
                "guild_id": self.guild_id,
                "user_id": user_id,
                "channel_id": channel_id,
            }
        if _member(scenario, user_id) is None:
            return _unknown(10007)
        return _unknown(10065)
