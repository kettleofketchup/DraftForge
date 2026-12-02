import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from django.test import SimpleTestCase, TestCase, override_settings

from discordbot import rate_limit, utils
from discordbot.rate_limit import _acquire_rate_limit_token
from discordbot.utils import _rate_limited_request

BACKEND_DIR = Path(__file__).resolve().parents[2]


class DiscordRateLimiterTest(TestCase):
    @override_settings(DISCORD_RATE_LIMIT=40, DISCORD_RATE_LIMIT_BURST=40)
    @patch("discordbot.rate_limit.redis_client")
    def test_acquire_token_succeeds(self, mock_redis: MagicMock) -> None:
        mock_redis.eval.return_value = 1
        self.assertTrue(_acquire_rate_limit_token())

    @override_settings(DISCORD_RATE_LIMIT=40, DISCORD_RATE_LIMIT_BURST=40)
    @patch("discordbot.rate_limit.redis_client")
    def test_acquire_token_blocks_when_empty(self, mock_redis: MagicMock) -> None:
        mock_redis.eval.side_effect = [0, 1]
        self.assertTrue(_acquire_rate_limit_token(max_wait=2.0))
        self.assertEqual(mock_redis.eval.call_count, 2)

    @override_settings(DISCORD_RATE_LIMIT=40, DISCORD_RATE_LIMIT_BURST=40)
    @patch("discordbot.rate_limit.redis_client")
    def test_acquire_token_timeout(self, mock_redis: MagicMock) -> None:
        mock_redis.eval.return_value = 0
        with self.assertRaises(requests.RequestException):
            _acquire_rate_limit_token(max_wait=0.1)


class RateLimitedRequestTest(TestCase):
    @patch("discordbot.utils._acquire_rate_limit_token")
    @patch("discordbot.utils.requests.request")
    def test_retries_on_429(
        self, mock_request: MagicMock, mock_acquire: MagicMock
    ) -> None:
        mock_acquire.return_value = True
        resp_429 = MagicMock(status_code=429)
        resp_429.json.return_value = {"retry_after": 0.01}
        resp_ok = MagicMock(status_code=200)
        resp_ok.json.return_value = {"id": "123"}
        mock_request.side_effect = [resp_429, resp_ok]
        result = _rate_limited_request("POST", "https://example.com", json={})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(mock_request.call_count, 2)


class RateLimitCompatTest(SimpleTestCase):
    def test_utils_reexports_limiter_names(self) -> None:
        self.assertIs(utils.DiscordRateLimitTimeout, rate_limit.DiscordRateLimitTimeout)
        self.assertIs(utils.rate_limit_key, rate_limit.rate_limit_key)
        self.assertIs(utils.redis_client, rate_limit.redis_client)

    @override_settings(DISCORD_RATE_LIMIT=40, DISCORD_RATE_LIMIT_BURST=40)
    @patch("discordbot.utils.redis_client")
    def test_utils_redis_client_patch_target_still_applies(
        self, mock_redis: MagicMock
    ) -> None:
        mock_redis.eval.return_value = 0
        with self.assertRaises(utils.DiscordRateLimitTimeout):
            utils._acquire_rate_limit_token(max_wait=0)
        mock_redis.eval.assert_called_once()

    def test_celery_import_loads_no_domain_modules(self) -> None:
        env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings_celery"}
        code = (
            "import os, sys\n"
            "import discordbot.rate_limit\n"
            "roots = {p.removesuffix('.py') for p in os.listdir('.')}\n"
            "loaded = sorted(m for m in sys.modules if m.split('.')[0] in roots"
            " and m.split('.')[0] not in {'config', 'common', 'telemetry'})\n"
            "print('loaded=' + ','.join(loaded))"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        self.assertEqual(
            result.stdout.strip().splitlines()[-1],
            "loaded=discordbot,discordbot.rate_limit",
        )
