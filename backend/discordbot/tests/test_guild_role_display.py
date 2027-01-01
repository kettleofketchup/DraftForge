from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import TestCase

from discordbot.services.roles import guild_role_display

GUILD_ID = "7001"


class GuildRoleDisplayTests(TestCase):
    def setUp(self) -> None:
        cache.delete(f"discord_roles_{GUILD_ID}")

    def tearDown(self) -> None:
        cache.delete(f"discord_roles_{GUILD_ID}")

    def test_returns_only_requested_roles(self) -> None:
        cache.set(
            f"discord_roles_{GUILD_ID}",
            [
                {"id": "1", "name": "Support", "color": 3447003},
                {"id": "2", "name": "Other", "color": 15158332},
            ],
        )
        self.assertEqual(
            guild_role_display(GUILD_ID, {"1", "9"}), {"1": ("Support", 3447003)}
        )

    def test_request_error_returns_empty(self) -> None:
        with patch(
            "discordbot.services.roles._fetch_guild_roles",
            side_effect=requests.ConnectionError,
        ):
            self.assertEqual(guild_role_display(GUILD_ID, {"1"}), {})
