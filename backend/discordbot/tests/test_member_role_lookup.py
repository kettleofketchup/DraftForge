from typing import Any
from unittest.mock import MagicMock, patch

import requests
from django.core.cache import cache
from django.test import TestCase, override_settings

from discordbot.services.discord_members import (
    MEMBER_LOOKUP_TIMEOUT_S,
    MEMBER_ROLES_CACHE_TTL_S,
    NOT_IN_GUILD_CACHE_TTL_S,
    GuildMemberRoles,
    get_member_role_ids,
    remember_member_roles,
)

GUILD = "876543210987654321"
MEMBER = "300000000000000001"
ROLE = "111111111111111111"
GET = "discordbot.services.discord_members.requests.get"


def _resp(status: int, payload: Any = None) -> MagicMock:
    resp = MagicMock(status_code=status)
    resp.json.return_value = payload
    return resp


@override_settings(
    DISCORD_BOT_TOKEN="t",
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "test_member_role_lookup",
        }
    },
)
class MemberRoleLookupTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    @patch(GET)
    def test_member_roles_are_fetched_once_and_cached(self, get: MagicMock) -> None:
        get.return_value = _resp(200, {"roles": [ROLE]})
        first = get_member_role_ids(GUILD, MEMBER)
        second = get_member_role_ids(GUILD, MEMBER)
        self.assertEqual(first, GuildMemberRoles(True, frozenset({ROLE})))
        self.assertEqual(second, first)
        get.assert_called_once()
        self.assertEqual(get.call_args.kwargs["timeout"], MEMBER_LOOKUP_TIMEOUT_S)
        self.assertTrue(
            get.call_args.args[0].endswith(f"/guilds/{GUILD}/members/{MEMBER}")
        )

    @patch(GET)
    def test_unknown_member_is_not_in_guild(self, get: MagicMock) -> None:
        get.return_value = _resp(404, {"code": 10007})
        self.assertEqual(
            get_member_role_ids(GUILD, MEMBER), GuildMemberRoles(False, frozenset())
        )

    @patch("discordbot.services.discord_members.cache.set")
    @patch(GET)
    def test_not_in_guild_is_cached_briefly(
        self, get: MagicMock, cache_set: MagicMock
    ) -> None:
        get.return_value = _resp(404, {"code": 10007})
        get_member_role_ids(GUILD, MEMBER)
        self.assertEqual(
            cache_set.call_args.kwargs["timeout"], NOT_IN_GUILD_CACHE_TTL_S
        )
        cache_set.reset_mock()
        remember_member_roles(GUILD, MEMBER, [ROLE])
        self.assertEqual(
            cache_set.call_args.kwargs["timeout"], MEMBER_ROLES_CACHE_TTL_S
        )

    @patch(GET)
    def test_unknown_guild_is_unavailable(self, get: MagicMock) -> None:
        get.return_value = _resp(404, {"code": 10004})
        self.assertIsNone(get_member_role_ids(GUILD, MEMBER))

    @patch(GET)
    def test_failures_are_unavailable(self, get: MagicMock) -> None:
        for failure in (
            requests.exceptions.Timeout("slow"),
            _resp(429, {"retry_after": 1}),
            _resp(500),
            _resp(200, ValueError("bad json")),
        ):
            with self.subTest(failure=failure):
                cache.clear()
                if isinstance(failure, Exception):
                    get.side_effect = failure
                else:
                    get.side_effect = None
                    get.return_value = failure
                    if isinstance(failure.json.return_value, Exception):
                        failure.json.side_effect = failure.json.return_value
                self.assertIsNone(get_member_role_ids(GUILD, MEMBER))

    @patch(GET, side_effect=requests.exceptions.ConnectionError("down"))
    def test_failure_falls_back_to_member_list(self, _get: MagicMock) -> None:
        cache.set(
            f"discord_members_{GUILD}",
            [{"user": {"id": MEMBER}, "roles": [ROLE]}],
        )
        self.assertEqual(
            get_member_role_ids(GUILD, MEMBER),
            GuildMemberRoles(True, frozenset({ROLE})),
        )

    @override_settings(DISCORD_BOT_TOKEN="")
    @patch(GET)
    def test_without_token_never_calls_discord(self, get: MagicMock) -> None:
        self.assertIsNone(get_member_role_ids(GUILD, MEMBER))
        get.assert_not_called()

    @patch(GET)
    def test_cache_only_mode(self, get: MagicMock) -> None:
        self.assertIsNone(get_member_role_ids(GUILD, MEMBER, network=False))
        remember_member_roles(GUILD, MEMBER, [ROLE])
        self.assertEqual(
            get_member_role_ids(GUILD, MEMBER, network=False),
            GuildMemberRoles(True, frozenset({ROLE})),
        )
        get.assert_not_called()
