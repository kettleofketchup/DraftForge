import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import requests
from django.conf import settings
from django.test import SimpleTestCase

from discordbot import membership_fetch as fetch

GUILD = "900000000000000070"
BOT = "900000000000000001"
HUMAN = "900000000000000002"


def member(discord_id: str = HUMAN, *, bot: bool = False) -> dict[str, Any]:
    return {
        "user": {"id": discord_id, "username": "tester", "bot": bot},
        "nick": "Nick",
    }


def response(status: int, body: Any) -> MagicMock:
    result = MagicMock(status_code=status, headers={})
    result.json.return_value = body
    return result


class MembershipFetchTests(SimpleTestCase):
    def setUp(self) -> None:
        self.get_patch = patch("discordbot.membership_fetch.requests.get")
        self.get = self.get_patch.start()
        self.addCleanup(self.get_patch.stop)
        self.sleep_patch = patch("discordbot.membership_fetch.time.sleep")
        self.sleep = self.sleep_patch.start()
        self.addCleanup(self.sleep_patch.stop)

    def roster(self, *pages: Any) -> None:
        self.get.side_effect = [
            response(200, {"id": BOT, "bot": True}),
            response(200, {"id": GUILD}),
            *(
                page
                if isinstance(page, (MagicMock, Exception))
                else response(200, page)
                for page in pages
            ),
        ]

    def assert_error(self, code: str) -> None:
        with self.assertRaises(fetch.MembershipFetchError) as caught:
            fetch.fetch_roster_strict(GUILD, token="token")
        self.assertEqual(caught.exception.code, code)

    def test_short_final_page(self) -> None:
        self.roster([member(BOT, bot=True), member()])
        result = fetch.fetch_roster_strict(GUILD, token="token")
        self.assertEqual((result.bot_id, result.raw_count, result.pages), (BOT, 2, 1))
        self.assertEqual([m.discord_id for m in result.members], [HUMAN])
        encoded = json.dumps(
            [[HUMAN, "tester", "Nick"]], separators=(",", ":"), ensure_ascii=False
        )
        self.assertEqual(result.digest, hashlib.sha256(encoded.encode()).hexdigest())
        self.assertEqual(self.get.call_args.kwargs["params"], {"limit": 1000})
        self.assertEqual(self.get.call_args.kwargs["timeout"], 10)

    def test_exact_full_final_page(self) -> None:
        page = [member(str(int(BOT) + n), bot=n == 0) for n in range(1000)]
        self.roster(page, [])
        result = fetch.fetch_roster_strict(GUILD, token="token")
        self.assertEqual(
            (result.raw_count, result.pages, len(result.members)), (1000, 2, 999)
        )
        self.assertEqual(
            self.get.call_args.kwargs["params"],
            {"limit": 1000, "after": page[-1]["user"]["id"]},
        )

    def test_literal_empty_roster_is_invalid(self) -> None:
        self.roster([])
        self.assert_error("invalid_roster")

    def test_bot_only_roster_is_zero_humans(self) -> None:
        self.roster([member(BOT, bot=True)])
        result = fetch.fetch_roster_strict(GUILD, token="token")
        self.assertEqual((result.raw_count, result.members), (1, []))

    def test_requesting_bot_missing_or_not_bot(self) -> None:
        for page in ([member()], [member(BOT)]):
            with self.subTest(page=page):
                self.roster(page)
                self.assert_error("invalid_roster")

    def test_duplicate_ids_invalid(self) -> None:
        self.roster([member(BOT, bot=True), member(), member()])
        self.assert_error("invalid_roster")

    def test_malformed_member_invalid(self) -> None:
        for bad in (
            None,
            {},
            {"user": []},
            member("123"),
            {"user": {"id": HUMAN, "username": "a", "bot": "false"}},
            {"user": {"id": HUMAN, "username": 123}},
            {"user": {"id": HUMAN, "username": "a", "bot": True}, "nick": 42},
        ):
            with self.subTest(bad=bad):
                self.roster([member(BOT, bot=True), bad])
                self.assert_error("invalid_roster")

    def test_nonlist_page_invalid(self) -> None:
        self.roster({"members": []})
        self.assert_error("invalid_roster")

    def test_nonadvancing_cursor_invalid(self) -> None:
        page = [member(str(int(BOT) + n), bot=n == 0) for n in range(1000)]
        self.roster(page, [member("800000000000000001")])
        self.assert_error("invalid_roster")

    def test_second_page_500_fails_no_partial(self) -> None:
        page = [member(str(int(BOT) + n), bot=n == 0) for n in range(1000)]
        self.roster(page, response(500, {}))
        self.assert_error("fetch_failed")

    def test_missing_token_bot_unavailable(self) -> None:
        with self.assertRaises(fetch.MembershipFetchError) as caught:
            fetch.fetch_roster_strict(GUILD, token="")
        self.assertEqual(caught.exception.code, "bot_unavailable")
        self.get.assert_not_called()
        self.assertIsInstance(
            fetch.fetch_member(GUILD, HUMAN, token=""), fetch.Unavailable
        )

    def test_bad_json_fetch_failed(self) -> None:
        bad = response(200, None)
        bad.json.side_effect = ValueError("invalid JSON")
        self.roster(bad)
        self.assert_error("fetch_failed")

    def test_401_403_mapping(self) -> None:
        for status, expected in ((401, "bot_unavailable"), (403, "missing_access")):
            with self.subTest(status=status):
                self.roster(response(status, {}))
                self.assert_error(expected)

    def test_50001_maps_intent_only_after_guild_ok(self) -> None:
        self.roster(response(403, {"code": 50001}))
        self.assert_error("members_intent_required")
        self.get.side_effect = [
            response(200, {"id": BOT, "bot": True}),
            response(403, {"code": 50001}),
        ]
        self.assert_error("missing_access")

    def test_bounded_429_then_rate_limited(self) -> None:
        self.roster(
            response(429, {"retry_after": 0.01}), response(429, {"retry_after": 0.01})
        )
        self.assert_error("rate_limited")
        self.sleep.assert_called_once_with(0.01)

    def test_429_retry_success_and_bad_delays(self) -> None:
        self.roster(response(429, {"retry_after": 0.01}), [member(BOT, bot=True)])
        self.assertEqual(fetch.fetch_roster_strict(GUILD, token="t").raw_count, 1)
        for delay in (None, -1, 11, "nan", "inf"):
            with self.subTest(delay=delay):
                self.roster(response(429, {"retry_after": delay}))
                self.assert_error("rate_limited")

    def test_timeout(self) -> None:
        self.roster(requests.Timeout())
        self.assert_error("fetch_failed")

    def test_budget_pages(self) -> None:
        page = [member(str(int(BOT) + n), bot=n == 0) for n in range(1000)]
        self.roster(page, [])
        with patch.object(fetch.limits, "MAX_PAGES", 1):
            self.assert_error("repair_incomplete")
        self.assertEqual(self.get.call_count, 3)

    def test_budget_members(self) -> None:
        self.roster([member(BOT, bot=True), member()])
        with patch.object(fetch.limits, "MAX_RAW_MEMBERS", 1):
            self.assert_error("repair_incomplete")

    def test_budget_elapsed(self) -> None:
        self.roster([member(BOT, bot=True)])
        now = [0.0]

        def clock() -> float:
            return now[0]

        replies = iter(
            [
                response(200, {"id": BOT, "bot": True}),
                response(200, {"id": GUILD}),
                response(200, [member(BOT, bot=True)]),
            ]
        )

        def slow_get(*args: Any, **kwargs: Any) -> MagicMock:
            now[0] += 81
            return next(replies)

        self.get.side_effect = slow_get
        with self.assertRaises(fetch.MembershipFetchError) as caught:
            fetch.fetch_roster_strict(GUILD, token="t", clock=clock)
        self.assertEqual(caught.exception.code, "repair_incomplete")

    def test_no_cache_touched(self) -> None:
        self.roster([member(BOT, bot=True)])
        with (
            patch(
                "django.core.cache.cache.get", side_effect=AssertionError("cache read")
            ),
            patch(
                "django.core.cache.cache.set", side_effect=AssertionError("cache write")
            ),
        ):
            self.assertEqual(fetch.fetch_roster_strict(GUILD, token="t").raw_count, 1)

    def test_member_get_matrix(self) -> None:
        bad_json = response(200, None)
        bad_json.json.side_effect = ValueError()
        cases = [
            (response(200, member()), fetch.Present),
            (response(404, {"code": 10007}), fetch.Absent),
            (response(404, {"code": 10004}), fetch.Unavailable),
            (response(404, {}), fetch.Unavailable),
            (response(401, {}), fetch.Unavailable),
            (response(403, {}), fetch.Unavailable),
            (response(429, {}), fetch.Unavailable),
            (requests.Timeout(), fetch.Unavailable),
            (bad_json, fetch.Unavailable),
            (response(200, {}), fetch.Unavailable),
            (response(200, member(BOT)), fetch.Unavailable),
        ]
        for reply, expected in cases:
            with self.subTest(reply=reply, expected=expected):
                self.get.side_effect = reply if isinstance(reply, Exception) else None
                self.get.return_value = reply
                observation = fetch.fetch_member(GUILD, HUMAN, token="t")
                self.assertIsInstance(observation, expected)
                if isinstance(observation, fetch.Present):
                    self.assertEqual(observation.member.discord_id, HUMAN)

    def test_access_proof_uses_aware_wall_clock_after_gets(self) -> None:
        stamp = datetime(2026, 11, 30, tzinfo=UTC)
        self.get.side_effect = [
            response(200, {"id": BOT, "bot": True}),
            response(200, {"id": GUILD}),
        ]

        def wall_clock() -> datetime:
            self.assertEqual(self.get.call_count, 2)
            return stamp

        proof = fetch.verify_guild_access(GUILD, token="t", wall_clock=wall_clock)
        self.assertEqual(
            (proof.bot_id, proof.guild_id, proof.checked_at), (BOT, GUILD, stamp)
        )
        self.get.side_effect = [
            response(200, {"id": BOT, "bot": True}),
            response(200, {"id": GUILD}),
        ]
        self.assertEqual(
            fetch.verify_guild_access(GUILD, token="t")
            .checked_at.utcoffset()
            .total_seconds(),
            0,
        )

    def test_access_rejects_failed_or_malformed_probes(self) -> None:
        for reply in (
            response(404, {}),
            response(200, []),
            response(200, {"id": "bad"}),
            requests.Timeout(),
        ):
            with self.subTest(reply=reply):
                self.get.side_effect = [response(200, {"id": BOT, "bot": True}), reply]
                with self.assertRaises(fetch.MembershipFetchError):
                    fetch.verify_guild_access(GUILD, token="t")

    def test_base_url_matches_settings(self) -> None:
        self.assertEqual(fetch.DISCORD_API_BASE_URL, settings.DISCORD_API_BASE_URL)

    def test_module_is_django_free(self) -> None:
        backend = Path(__file__).resolve().parents[2]
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                "import sys; sys.path.insert(0, '.'); import discordbot.membership_fetch; assert not any(n == 'django' or n.startswith('django.') for n in sys.modules)",
            ],
            cwd=backend,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
