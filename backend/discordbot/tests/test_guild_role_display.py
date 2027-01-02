from unittest.mock import MagicMock, patch

import requests
from django.core.cache import cache
from django.test import TestCase

from discordbot.services.roles import guild_role_display, invalidate_guild_roles

GUILD_ID = "7001"


class GuildRoleDisplayTests(TestCase):
    def setUp(self) -> None:
        invalidate_guild_roles(GUILD_ID)
        self.addCleanup(invalidate_guild_roles, GUILD_ID)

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

    @patch("discordbot.services.roles.log")
    def test_request_error_returns_empty(self, log: MagicMock) -> None:
        with patch(
            "discordbot.services.roles._fetch_guild_roles",
            side_effect=requests.ConnectionError,
        ):
            self.assertEqual(guild_role_display(GUILD_ID, {"1"}), {})
        log.warning.assert_called_once_with(
            "guild_roles_unavailable",
            system="events",
            subsystem="rosters",
            guild_id=GUILD_ID,
        )

    def test_failure_is_cached_briefly(self) -> None:
        with patch(
            "discordbot.services.roles._fetch_guild_roles",
            side_effect=requests.HTTPError,
        ) as fetch:
            self.assertEqual(guild_role_display(GUILD_ID, {"1"}), {})
            self.assertEqual(guild_role_display(GUILD_ID, {"1"}), {})
        fetch.assert_called_once()

    def test_invalidate_clears_failure_marker(self) -> None:
        with patch(
            "discordbot.services.roles._fetch_guild_roles",
            side_effect=requests.HTTPError,
        ):
            guild_role_display(GUILD_ID, {"1"})
        invalidate_guild_roles(GUILD_ID)
        with patch(
            "discordbot.services.roles._fetch_guild_roles",
            return_value=[{"id": "1", "name": "Support", "color": 3447003}],
        ) as fetch:
            self.assertEqual(
                guild_role_display(GUILD_ID, {"1"}), {"1": ("Support", 3447003)}
            )
        fetch.assert_called_once()
