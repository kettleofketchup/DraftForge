from typing import Any
from unittest.mock import MagicMock, patch

import requests
from django.core.cache import cache
from django.test import override_settings
from rest_framework.response import Response
from structlog.testing import capture_logs

from discordbot.permissions.schemas import ActionKind, PermissionChecksResponse
from discordbot.tests.test_permission_reader import C, G, scenario
from league.models import League
from org.models import Organization
from seasons.models import LeagueSeasonSettings
from seasons.tests.fixtures import make_org_league
from seasons.tests.test_permissions_matrix import (
    ADMINS,
    discord_channels_url,
    discord_checks_url,
    discord_roles_url,
    notification_options_url,
)
from seasons.tests.test_templates_api import TemplateCase

OTHER_GUILD = "800000000000000002"
CHANNELS: list[dict[str, Any]] = [
    {"id": "1", "name": "general", "type": 0},
    {"id": "2", "name": "Lobby Voice", "type": 2},
    {"id": "3", "name": "news", "type": 5, "parent_id": "6"},
    {"id": "5", "name": "lfg-forum", "type": 15},
    {"id": "6", "name": "Category", "type": 4},
]
DISCORD_ROLES: list[dict[str, Any]] = [
    {"id": G, "name": "@everyone", "color": 0, "mentionable": True},
    {"id": "2", "name": "Bot", "color": 0, "managed": True, "mentionable": True},
    {"id": "3", "name": "League", "color": 7, "mentionable": True, "position": 1},
    {"id": "4", "name": "Moderator", "color": 0, "mentionable": False},
    {"id": "5", "name": "Unknown", "color": 0},
]


def _resp(body: list[dict[str, Any]]) -> MagicMock:
    response = MagicMock(status_code=200)
    response.json.return_value = body
    return response


@override_settings(
    TEST=True,
    DISCORD_BOT_TOKEN="synthetic",
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "test_season_discord_lists",
        }
    },
)
class DiscordListCase(TemplateCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        Organization.objects.filter(pk=cls.org.pk).update(discord_server_id=G)
        cls.org.refresh_from_db()

    def setUp(self) -> None:
        cache.clear()
        self.addCleanup(cache.clear)
        cache.set(f"discord_perm_fixture:{G}", scenario())
        self.discord: MagicMock = self.enterContext(
            patch("requests.get", side_effect=self.discord_get)
        )
        self.fail_with: Exception | None = None

    def discord_get(self, url: str, **_: object) -> MagicMock:
        if self.fail_with is not None:
            raise self.fail_with
        self.assertIn(f"/guilds/{G}/", url)
        return _resp(CHANNELS if url.endswith("/channels") else DISCORD_ROLES)

    def check(
        self, *, league: League | None = None, role: str = "league_admin", **body: Any
    ) -> Response:
        data = {
            "checks": [{"key": "post", "action": "announcement", "channel_id": C}]
        } | body
        return self.client_for(role).post(
            discord_checks_url(league or self.league), data, format="json"
        )

    def responses(self, role: str = "league_admin") -> list[Response]:
        client = self.client_for(role)
        return [
            client.get(discord_channels_url(self.league)),
            client.get(discord_roles_url(self.league)),
            self.check(role=role),
        ]


class DiscordListAccessTest(DiscordListCase):
    def test_admin_of_another_league_is_refused(self) -> None:
        _, other = make_org_league()
        sibling = League.objects.create(organization=self.org, name="Sibling league")
        LeagueSeasonSettings.objects.create(league=sibling, enabled=True)
        client = self.admin()
        for league in (other, sibling):
            with self.subTest(league=league.name):
                for response in (
                    client.get(discord_channels_url(league)),
                    client.get(discord_roles_url(league)),
                    self.check(league=league),
                ):
                    self.assertEqual(response.status_code, 403)
        self.discord.assert_not_called()

    def test_league_admin_still_cannot_use_the_organization_lists(self) -> None:
        client = self.admin()
        base = f"/api/discord/organizations/{self.org.pk}"
        self.assertEqual(client.get(f"{base}/channels/").status_code, 403)
        self.assertEqual(client.get(f"{base}/roles/").status_code, 403)

    def test_unknown_league_404(self) -> None:
        client = self.client_for("site_admin")
        for path in ("channels", "roles"):
            url = f"/api/leagues/999999/seasons/discord/{path}/"
            self.assertEqual(client.get(url).status_code, 404)

    def test_caller_cannot_choose_the_server(self) -> None:
        other = Organization.objects.create(
            name="Other server", discord_server_id=OTHER_GUILD
        )
        client = self.admin()
        params = {
            "organization": str(other.pk),
            "organization_id": str(other.pk),
            "guild_id": OTHER_GUILD,
        }
        for url in (discord_channels_url(self.league), discord_roles_url(self.league)):
            self.assertEqual(client.get(url, params).status_code, 200)
        for call in self.discord.call_args_list:
            self.assertIn(f"/guilds/{G}/", call.args[0])
        for field in ("guild_id", "organization_id"):
            self.assert_code(self.check(**{field: OTHER_GUILD}), "invalid_request")


class DiscordListTest(DiscordListCase):
    def list_channels(self, **params: str) -> list[dict[str, Any]]:
        response = self.admin().get(discord_channels_url(self.league), params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["channels"]

    def list_roles(
        self, role: str = "league_admin", **params: str
    ) -> list[dict[str, Any]]:
        response = self.client_for(role).get(discord_roles_url(self.league), params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["roles"]

    def test_text_and_announcement_channels_only(self) -> None:
        expected = [
            {
                "id": "1",
                "name": "general",
                "type": 0,
                "type_label": "text",
                "parent_id": None,
            },
            {
                "id": "3",
                "name": "news",
                "type": 5,
                "type_label": "announcement",
                "parent_id": "6",
            },
        ]
        self.assertEqual(self.list_channels(), expected)
        self.assertEqual(self.list_channels(kind="voice"), expected)

    def test_the_organization_list_keeps_its_forums(self) -> None:
        self.list_channels()
        response = self.client_for("org_admin").get(
            f"/api/discord/organizations/{self.org.pk}/channels/"
        )
        self.assertEqual({c["type"] for c in response.json()["channels"]}, {0, 5, 15})
        self.assertEqual(self.discord.call_count, 1)

    def test_mentionable_roles_only_even_for_organization_admins(self) -> None:
        expected = [
            {
                "id": "3",
                "name": "League",
                "color": 7,
                "mentionable": True,
                "position": 1,
                "permissions": "0",
                "above_bot": True,
            }
        ]
        for role in sorted(ADMINS):
            with self.subTest(role=role):
                self.assertEqual(self.list_roles(role), expected)

    def test_refresh_refetches(self) -> None:
        for fetch in (self.list_channels, self.list_roles):
            with self.subTest(fetch=fetch.__name__):
                self.discord.reset_mock()
                fetch()
                fetch()
                self.assertEqual(self.discord.call_count, 1)
                fetch(refresh="true")
                self.assertEqual(self.discord.call_count, 2)

    def test_lists_work_while_seasons_are_off(self) -> None:
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        self.assertEqual(len(self.list_channels()), 2)
        self.assertEqual(len(self.list_roles()), 1)

    def test_discord_failure_is_503(self) -> None:
        self.fail_with = requests.ConnectionError("down")
        client = self.admin()
        for url in (discord_channels_url(self.league), discord_roles_url(self.league)):
            with self.subTest(url=url), capture_logs() as logs:
                response = client.get(url)
                self.assertEqual(response.status_code, 503, response.content)
                self.assertEqual(response.json()["code"], "discord_unavailable")
                self.assertIn(
                    "season_discord_list_failed", [log["event"] for log in logs]
                )


class DiscordPermissionCheckTest(DiscordListCase):
    def test_announcement_is_checked_on_the_organizations_server(self) -> None:
        response = self.check()
        self.assertEqual(response.status_code, 200, response.content)
        body = PermissionChecksResponse.model_validate(response.json())
        self.assertEqual(body.guild_id, G)
        self.assertEqual(body.checks[0].status, "verified")

    def test_every_other_action_is_refused(self) -> None:
        with patch("discordbot.permissions.service.run_checks") as run:
            for action in ActionKind:
                if action == ActionKind.ANNOUNCEMENT:
                    continue
                with self.subTest(action=action):
                    response = self.check(
                        checks=[
                            {"key": "ok", "action": "announcement", "channel_id": C},
                            {"key": "no", "action": action.value, "channel_id": C},
                        ]
                    )
                    self.assertEqual(response.status_code, 400)
        run.assert_not_called()

    def test_invalid_body_has_a_season_code(self) -> None:
        for checks in ([], [{"key": "post", "action": "nope"}]):
            self.assert_code(self.check(checks=checks), "invalid_request")

    def test_refresh_is_throttled_after_five(self) -> None:
        states = [
            self.check(refresh=True).json()["checks"][0]["refresh_state"]
            for _ in range(6)
        ]
        self.assertNotIn("throttled", states[:5])
        self.assertEqual(states[5], "throttled")


class DiscordLinkedTest(DiscordListCase):
    def linked(self) -> bool:
        response = self.client_for("site_admin").get(
            notification_options_url(self.league)
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["discord_linked"]

    def test_organization_with_a_server(self) -> None:
        self.assertTrue(self.linked())

    def test_organization_without_a_server(self) -> None:
        for value in (None, ""):
            Organization.objects.filter(pk=self.org.pk).update(discord_server_id=value)
            with self.subTest(value=value):
                self.assertFalse(self.linked())
                for response in self.responses():
                    self.assert_code(response, "discord_not_linked")
        self.discord.assert_not_called()

    def test_league_without_an_organization(self) -> None:
        League.objects.filter(pk=self.league.pk).update(organization=None)
        self.assertFalse(self.linked())
        for response in self.responses("site_admin"):
            self.assert_code(response, "discord_not_linked")
        self.discord.assert_not_called()
