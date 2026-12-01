from typing import Any
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from structlog.testing import capture_logs

from discordbot.server_management import discord_api
from discordbot.server_management.discord_api import DiscordWriteError, Err, Ok
from discordbot.server_management.fake import (
    arm_fake_guild,
    disarm_fake_guild,
    fake_writes,
)

GUILD = "100000000000000001"
ROLE = "100000000000000003"
CHANNEL = "100000000000000005"
CATEGORY = "100000000000000006"
USER = "100000000000000007"
TOKEN = "bot-token-secret-value"


def response(
    status: int, body: Any = None, headers: dict[str, str] | None = None
) -> MagicMock:
    resp = MagicMock(status_code=status)
    resp.headers = headers or {}
    if body is None:
        resp.json.side_effect = ValueError("no body")
    else:
        resp.json.return_value = body
    return resp


def members(start: int, count: int) -> list[dict[str, Any]]:
    return [
        {"user": {"id": str(200000000000000000 + i)}, "roles": []}
        for i in range(start, start + count)
    ]


@override_settings(
    DISCORD_BOT_TOKEN=TOKEN,
    TEST=True,
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "test_dsm_discord_api",
        }
    },
)
class DiscordApiTests(SimpleTestCase):
    def setUp(self) -> None:
        cache.clear()
        self.request: MagicMock = self.enterContext(
            patch("discordbot.server_management.discord_api.requests.request")
        )
        self.sleep: MagicMock = self.enterContext(
            patch("discordbot.server_management.discord_api.time.sleep")
        )
        self.acquire: MagicMock = self.enterContext(
            patch("discordbot.rate_limit._acquire_rate_limit_token", return_value=True)
        )

    def test_retry_after_from_body(self) -> None:
        self.request.side_effect = [
            response(429, {"retry_after": 1.5}),
            response(200, [{"id": ROLE}]),
        ]
        result = discord_api.list_roles(GUILD)
        self.assertEqual(result, Ok([{"id": ROLE}]))
        self.sleep.assert_called_once_with(1.5)

    def test_retry_after_from_header(self) -> None:
        self.request.side_effect = [
            response(429, None, {"Retry-After": "2"}),
            response(200, []),
        ]
        self.assertEqual(discord_api.list_channels(GUILD), Ok([]))
        self.sleep.assert_called_once_with(2.0)

    def test_retry_after_over_cap_returns_rate_limited(self) -> None:
        self.request.return_value = response(429, {"retry_after": 60})
        result = discord_api.list_roles(GUILD)
        assert isinstance(result, Err)
        self.assertEqual(result.code, DiscordWriteError.rate_limited)
        self.assertEqual(result.retry_after, 60.0)
        self.sleep.assert_not_called()
        self.assertEqual(self.request.call_count, 1)

    def test_three_retries_then_rate_limited(self) -> None:
        self.request.return_value = response(429, {"retry_after": 0.5})
        result = discord_api.list_roles(GUILD)
        assert isinstance(result, Err)
        self.assertEqual(result.code, DiscordWriteError.rate_limited)
        self.assertEqual(self.request.call_count, 4)
        self.assertEqual(self.sleep.call_count, 3)

    def test_error_mapping(self) -> None:
        cases: list[tuple[int, dict[str, Any] | None, DiscordWriteError]] = [
            (401, {"code": 0}, DiscordWriteError.auth),
            (403, {"code": 50013}, DiscordWriteError.missing_permissions),
            (403, {"code": 50001}, DiscordWriteError.missing_access),
            (404, {"code": 10003}, DiscordWriteError.not_found),
            (404, None, DiscordWriteError.not_found),
            (404, {"code": 10065}, DiscordWriteError.not_in_voice),
            (404, {"code": 10007}, DiscordWriteError.not_in_guild),
            (404, {"code": 10004}, DiscordWriteError.bot_missing),
            (400, {"code": 40032}, DiscordWriteError.not_in_voice),
            (400, {"code": 30013}, DiscordWriteError.guild_channel_limit),
            (400, {"code": 30005}, DiscordWriteError.guild_role_limit),
            (
                400,
                {
                    "code": 50035,
                    "message": "Invalid Form Body",
                    "errors": {
                        "parent_id": {
                            "_errors": [
                                {
                                    "code": "CHANNEL_PARENT_MAX_CHANNELS",
                                    "message": "Maximum number of channels in "
                                    "category reached (50)",
                                }
                            ]
                        }
                    },
                },
                DiscordWriteError.category_full,
            ),
            (
                400,
                {"code": 50035, "errors": {"name": {}}},
                DiscordWriteError.http_error,
            ),
            (500, None, DiscordWriteError.http_error),
        ]
        for status, body, expected in cases:
            with self.subTest(status=status, body=body):
                self.request.reset_mock()
                self.request.side_effect = None
                self.request.return_value = response(status, body)
                result = discord_api.delete_channel(CHANNEL, "test")
                assert isinstance(result, Err)
                self.assertEqual(result.code, expected)
                self.assertEqual(result.http_status, status)

    def test_transport_error_is_http_error(self) -> None:
        self.request.side_effect = discord_api.requests.ConnectionError("down")
        result = discord_api.list_roles(GUILD)
        assert isinstance(result, Err)
        self.assertEqual(result.code, DiscordWriteError.http_error)
        self.assertIsNone(result.http_status)

    def test_limiter_timeout_is_rate_limited(self) -> None:
        self.acquire.side_effect = discord_api.rate_limit.DiscordRateLimitTimeout()
        result = discord_api.list_roles(GUILD)
        assert isinstance(result, Err)
        self.assertEqual(result.code, DiscordWriteError.rate_limited)
        self.request.assert_not_called()

    def test_audit_reason_header_present(self) -> None:
        self.request.return_value = response(204)
        self.assertEqual(
            discord_api.add_member_role(GUILD, USER, ROLE, "role sync"), Ok(None)
        )
        kwargs = self.request.call_args.kwargs
        self.assertTrue(
            kwargs["headers"]["X-Audit-Log-Reason"].startswith("DraftForge: ")
        )
        self.assertEqual(kwargs["timeout"], discord_api.DISCORD_HTTP_TIMEOUT_S)
        self.assertEqual(self.request.call_args.args[0], "PUT")
        self.assertTrue(
            self.request.call_args.args[1].endswith(
                f"/guilds/{GUILD}/members/{USER}/roles/{ROLE}"
            )
        )

    def test_token_not_logged(self) -> None:
        self.request.return_value = response(403, {"code": 50013})
        with capture_logs() as logs:
            discord_api.create_role(GUILD, "DF Admin", "create role")
        self.assertTrue(logs)
        self.assertNotIn(TOKEN, repr(logs))

    def test_create_role_payload(self) -> None:
        self.request.return_value = response(200, {"id": ROLE})
        self.assertEqual(
            discord_api.create_role(GUILD, "DF Admin", "create role"),
            Ok({"id": ROLE}),
        )
        self.assertEqual(
            self.request.call_args.kwargs["json"],
            {
                "name": "DF Admin",
                "permissions": "0",
                "mentionable": False,
                "hoist": False,
            },
        )

    def test_edit_role_sends_only_given_fields(self) -> None:
        self.request.return_value = response(200, {"id": ROLE})
        discord_api.edit_role(GUILD, ROLE, name="DF Staff", reason="rename")
        self.assertEqual(self.request.call_args.kwargs["json"], {"name": "DF Staff"})

    def test_create_channel_has_no_permission_overwrites(self) -> None:
        self.request.return_value = response(201, {"id": CHANNEL})
        discord_api.create_channel(
            GUILD,
            name="Team 1 Voice",
            type=2,
            parent_id=CATEGORY,
            user_limit=5,
            reason="team channels",
        )
        payload = self.request.call_args.kwargs["json"]
        self.assertNotIn("permission_overwrites", payload)
        self.assertEqual(
            payload,
            {"name": "Team 1 Voice", "type": 2, "parent_id": CATEGORY, "user_limit": 5},
        )

    def test_overwrite_payload_type_zero(self) -> None:
        self.request.return_value = response(204)
        discord_api.put_role_overwrite(CHANNEL, ROLE, 1024, reason="overwrites")
        self.assertEqual(
            self.request.call_args.kwargs["json"],
            {"type": 0, "allow": "1024", "deny": "0"},
        )
        self.assertTrue(
            self.request.call_args.args[1].endswith(
                f"/channels/{CHANNEL}/permissions/{ROLE}"
            )
        )

    def test_move_member_payload(self) -> None:
        self.request.return_value = response(200, {})
        discord_api.move_member(GUILD, USER, CHANNEL, "move")
        self.assertEqual(self.request.call_args.kwargs["json"], {"channel_id": CHANNEL})
        discord_api.clear_server_mute(GUILD, USER, "unmute")
        self.assertEqual(
            self.request.call_args.kwargs["json"], {"mute": False, "deaf": False}
        )

    def test_fake_source_records_when_armed(self) -> None:
        arm_fake_guild(
            GUILD,
            {
                "roles": [{"id": GUILD, "name": "@everyone", "permissions": "0"}],
                "channels": [
                    {"id": CATEGORY, "type": 4, "name": "Tournament Category"}
                ],
                "members": [],
                "voice_states": {},
            },
        )
        created = discord_api.create_role(GUILD, "DF Admin", "create role")
        assert isinstance(created, Ok)
        put = discord_api.put_role_overwrite(
            CATEGORY, created.value["id"], 1024, reason="overwrites"
        )
        self.assertEqual(put, Ok(None))
        self.request.assert_not_called()
        writes = fake_writes(GUILD)
        self.assertEqual(
            [(w["method"], w["path"]) for w in writes],
            [
                ("POST", f"/guilds/{GUILD}/roles"),
                ("PUT", f"/channels/{CATEGORY}/permissions/{created.value['id']}"),
            ],
        )
        roles = discord_api.list_roles(GUILD)
        assert isinstance(roles, Ok)
        self.assertIn("DF Admin", [r["name"] for r in roles.value])
        channels = discord_api.list_channels(GUILD)
        assert isinstance(channels, Ok)
        self.assertEqual(
            channels.value[0]["permission_overwrites"],
            [{"id": created.value["id"], "type": 0, "allow": "1024", "deny": "0"}],
        )
        disarm_fake_guild(GUILD)
        self.assertEqual(fake_writes(GUILD), [])

    def test_fake_inactive_without_test_setting(self) -> None:
        arm_fake_guild(GUILD, {"roles": []})
        self.request.return_value = response(200, [])
        with override_settings(TEST=False):
            discord_api.list_roles(GUILD)
        self.request.assert_called_once()

    def test_limiter_consulted_before_each_request(self) -> None:
        self.request.side_effect = [
            response(429, {"retry_after": 0.1}),
            response(200, []),
        ]
        discord_api.list_roles(GUILD)
        self.assertEqual(self.acquire.call_count, 2)
        self.assertEqual(self.request.call_count, 2)

    def test_list_members_two_pages_complete(self) -> None:
        first = members(0, 1000)
        second = members(1000, 3)
        self.request.side_effect = [response(200, first), response(200, second)]
        result = discord_api.list_members(GUILD)
        self.assertEqual(result, Ok(first + second))
        params = [c.kwargs["params"] for c in self.request.call_args_list]
        self.assertEqual(params[0], {"limit": 1000})
        self.assertEqual(params[1], {"limit": 1000, "after": first[-1]["user"]["id"]})

    def test_list_members_page_failure_returns_err(self) -> None:
        self.request.side_effect = [response(200, members(0, 1000)), response(500)]
        result = discord_api.list_members(GUILD)
        assert isinstance(result, Err)
        self.assertEqual(result.code, DiscordWriteError.http_error)

    @override_settings(DISCORD_BOT_TOKEN="")
    def test_list_members_missing_token_returns_err(self) -> None:
        result = discord_api.list_members(GUILD)
        assert isinstance(result, Err)
        self.assertEqual(result.code, DiscordWriteError.auth)
        self.request.assert_not_called()

    @override_settings(DISCORD_BOT_TOKEN="")
    def test_list_members_served_by_fake_when_armed(self) -> None:
        listed = members(0, 3)
        arm_fake_guild(GUILD, {"members": listed})
        self.assertEqual(discord_api.list_members(GUILD), Ok(listed))
        self.request.assert_not_called()

    def test_fake_moves_and_voice_states(self) -> None:
        other = "100000000000000008"
        arm_fake_guild(
            GUILD,
            {
                "members": [
                    {"user": {"id": USER}, "roles": []},
                    {"user": {"id": other}, "roles": []},
                ],
                "voice_states": {USER: CATEGORY},
            },
        )
        self.assertEqual(discord_api.move_member(GUILD, USER, CHANNEL, "m"), Ok(None))
        state = discord_api.get_voice_state(GUILD, USER)
        assert isinstance(state, Ok)
        self.assertEqual(state.value["channel_id"], CHANNEL)
        for result in (
            discord_api.move_member(GUILD, other, CHANNEL, "m"),
            discord_api.clear_server_mute(GUILD, other, "unmute"),
            discord_api.get_voice_state(GUILD, other),
        ):
            assert isinstance(result, Err)
            self.assertEqual(result.code, DiscordWriteError.not_in_voice)
        missing = discord_api.get_voice_state(GUILD, "100000000000000099")
        assert isinstance(missing, Err)
        self.assertEqual(missing.code, DiscordWriteError.not_in_guild)
        self.assertEqual(
            discord_api.add_member_role(GUILD, other, ROLE, "sync"), Ok(None)
        )
        member = discord_api.get_member(GUILD, other)
        assert isinstance(member, Ok)
        self.assertEqual(member.value["roles"], [ROLE])
        self.request.assert_not_called()

    def test_get_voice_state_not_in_voice(self) -> None:
        self.request.return_value = response(404, {"code": 10065})
        result = discord_api.get_voice_state(GUILD, USER)
        assert isinstance(result, Err)
        self.assertEqual(result.code, DiscordWriteError.not_in_voice)

    @override_settings(
        SOCIAL_AUTH_DISCORD_KEY="100000000000000010",
        SOCIAL_AUTH_DISCORD_SECRET="client-secret",
        DISCORD_BOT_CLIENT_SECRET=None,
    )
    def test_exchange_install_code_form_post(self) -> None:
        self.request.return_value = response(
            200, {"access_token": "x", "guild": {"id": GUILD}}
        )
        result = discord_api.exchange_install_code(
            "code123", "https://example.test/cb", "100000000000000010"
        )
        assert isinstance(result, Ok)
        self.assertEqual(result.value["guild"]["id"], GUILD)
        kwargs = self.request.call_args.kwargs
        self.assertEqual(kwargs["data"]["grant_type"], "authorization_code")
        self.assertEqual(kwargs["data"]["code"], "code123")
        self.assertEqual(kwargs["data"]["client_secret"], "client-secret")
        self.assertEqual(kwargs["timeout"], discord_api.DISCORD_HTTP_TIMEOUT_S)
        self.acquire.assert_not_called()
        self.assertNotIn("Authorization", kwargs.get("headers", {}))

    @override_settings(
        SOCIAL_AUTH_DISCORD_KEY="100000000000000010",
        SOCIAL_AUTH_DISCORD_SECRET="exchange-secret",
        DISCORD_BOT_CLIENT_SECRET=None,
    )
    def test_exchange_rate_limit_is_single_attempt_without_bot_bucket(self) -> None:
        self.request.return_value = response(429, {"retry_after": 2})
        with capture_logs() as logs:
            result = discord_api.exchange_install_code(
                "exchange-code", "https://example.test/cb", "100000000000000010"
            )
        assert isinstance(result, Err)
        self.assertEqual(result.code, DiscordWriteError.rate_limited)
        self.assertEqual(result.retry_after, 2)
        self.assertEqual(self.request.call_count, 1)
        self.acquire.assert_not_called()
        self.sleep.assert_not_called()
        self.assertNotIn("exchange-code", repr(logs))
        self.assertNotIn("exchange-secret", repr(logs))

    @override_settings(
        SOCIAL_AUTH_DISCORD_KEY="100000000000000010",
        SOCIAL_AUTH_DISCORD_SECRET="exchange-secret",
        DISCORD_BOT_CLIENT_SECRET=None,
    )
    def test_exchange_network_failure_does_not_consult_bot_bucket(self) -> None:
        self.request.side_effect = discord_api.requests.Timeout("exchange-code")
        with capture_logs() as logs:
            result = discord_api.exchange_install_code(
                "exchange-code", "https://example.test/cb", "100000000000000010"
            )
        assert isinstance(result, Err)
        self.assertEqual(result.code, DiscordWriteError.http_error)
        self.acquire.assert_not_called()
        self.sleep.assert_not_called()
        self.assertEqual(self.request.call_count, 1)
        self.assertNotIn("exchange-code", repr(logs))

    @override_settings(
        SOCIAL_AUTH_DISCORD_KEY="200000000000000010",
        SOCIAL_AUTH_DISCORD_SECRET="login-secret",
        DISCORD_BOT_CLIENT_SECRET=None,
    )
    def test_distinct_application_without_bot_secret_is_refused(self) -> None:
        result = discord_api.exchange_install_code(
            "code", "https://example.test/cb", "100000000000000010"
        )
        self.assertEqual(result, Err(DiscordWriteError.auth))
        self.request.assert_not_called()

    @override_settings(
        SOCIAL_AUTH_DISCORD_KEY="200000000000000010",
        SOCIAL_AUTH_DISCORD_SECRET="login-secret",
        DISCORD_BOT_CLIENT_SECRET="bot-secret",
    )
    def test_distinct_application_uses_only_dedicated_bot_secret(self) -> None:
        self.request.return_value = response(200, {"guild": {"id": GUILD}})
        result = discord_api.exchange_install_code(
            "code", "https://example.test/cb", "100000000000000010"
        )
        self.assertIsInstance(result, Ok)
        self.assertEqual(
            self.request.call_args.kwargs["data"]["client_secret"], "bot-secret"
        )
        self.assertEqual(
            self.request.call_args.kwargs["data"]["client_id"], "100000000000000010"
        )

    @override_settings(
        SOCIAL_AUTH_DISCORD_KEY="100000000000000010",
        SOCIAL_AUTH_DISCORD_SECRET="login-secret",
        DISCORD_BOT_CLIENT_SECRET="wrong-bot-secret",
    )
    def test_dedicated_secret_rejected_upstream_never_falls_back(self) -> None:
        self.request.return_value = response(401, {"error": "invalid_client"})
        with capture_logs() as logs:
            result = discord_api.exchange_install_code(
                "code", "https://example.test/cb", "100000000000000010"
            )
        assert isinstance(result, Err)
        self.assertEqual(result.code, DiscordWriteError.auth)
        self.assertEqual(self.request.call_count, 1)
        self.assertEqual(
            self.request.call_args.kwargs["data"]["client_secret"], "wrong-bot-secret"
        )
        self.assertNotIn("wrong-bot-secret", repr(logs))
        self.assertNotIn("login-secret", repr(logs))
