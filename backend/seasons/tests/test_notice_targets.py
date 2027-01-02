from typing import Any
from unittest.mock import patch

import requests
from django.core.cache import cache
from rest_framework.response import Response

from discordbot.tests.test_permission_reader import G
from league.models import League
from org.models import Organization
from seasons.models import Season, SeasonTemplate
from seasons.notices.config import resolve_config
from seasons.notices.schemas import NotificationConfig, default_notifications
from seasons.notices.targets import mentionable_role
from seasons.tests.fixtures import make_season
from seasons.tests.test_discord_lists_api import DiscordListCase, _resp
from seasons.tests.test_notifications_api import config_with
from seasons.tests.test_permissions_matrix import (
    notifications_url,
    save_as_url,
    template_url,
    templates_url,
)

TEXT = "700000000000000001"
NEWS = "700000000000000002"
FORUM = "700000000000000003"
VOICE = "700000000000000004"
GONE = "700000000000000009"
PING = "600000000000000001"
STAFF = "600000000000000002"
BOT = "600000000000000003"
CHANNELS: list[dict[str, Any]] = [
    {"id": TEXT, "name": "general", "type": 0},
    {"id": NEWS, "name": "news", "type": 5},
    {"id": FORUM, "name": "forum", "type": 15},
    {"id": VOICE, "name": "voice", "type": 2},
]
ROLES: list[dict[str, Any]] = [
    {"id": G, "name": "@everyone", "color": 0, "mentionable": True},
    {"id": PING, "name": "League", "color": 0, "mentionable": True},
    {"id": STAFF, "name": "Staff", "color": 0, "mentionable": False},
    {"id": BOT, "name": "Bot", "color": 0, "managed": True, "mentionable": True},
]


def reminder(**fields: object) -> dict[str, object]:
    return config_with(season__match_reminder={"delivery": "both", **fields})


class TargetCase(DiscordListCase):
    def setUp(self) -> None:
        super().setUp()
        self.channels = list(CHANNELS)
        self.season = make_season(
            self.league, status="regular_season", notifications=default_notifications()
        )

    def discord_get(self, url: str, **_: object) -> Any:
        if self.fail_with is not None:
            raise self.fail_with
        self.assertIn(f"/guilds/{G}/", url)
        return _resp(self.channels if url.endswith("/channels") else ROLES)

    def fetches(self, kind: str) -> int:
        return sum(c.args[0].endswith(f"/{kind}") for c in self.discord.call_args_list)

    def save(self, config: object, role: str = "league_admin") -> Response:
        return self.client_for(role).put(
            notifications_url(self.season), config, format="json"
        )

    def saved(self) -> dict[str, Any]:
        return Season.objects.get(pk=self.season.pk).notifications

    def store(self, config: dict[str, object]) -> None:
        Season.objects.filter(pk=self.season.pk).update(notifications=config)


class SeasonTargetTest(TargetCase):
    def test_channels_and_roles_of_the_server_are_saved(self) -> None:
        for channel in (TEXT, NEWS):
            with self.subTest(channel=channel):
                response = self.save(
                    {
                        **reminder(channel_id=channel, mention_role_id=PING),
                        "channel_id": channel,
                    }
                )
                self.assertEqual(response.status_code, 200, response.content)
                config = resolve_config(self.saved())
                entry = next(
                    m for m in config.messages if m.key == "season.match_reminder"
                )
                self.assertEqual(config.channel_id, channel)
                self.assertEqual(
                    (entry.delivery, entry.channel_id, entry.mention_role_id),
                    ("both", channel, PING),
                )

    def test_refused_ids_are_not_stored(self) -> None:
        for name, config, code in (
            ("unknown channel", reminder(channel_id=GONE), "unknown_channel"),
            ("forum", reminder(channel_id=FORUM), "unknown_channel"),
            ("voice", reminder(channel_id=VOICE), "unknown_channel"),
            ("default", {**config_with(), "channel_id": GONE}, "unknown_channel"),
            ("unknown role", reminder(mention_role_id=GONE), "unknown_role"),
            ("managed", reminder(mention_role_id=BOT), "unknown_role"),
            ("everyone", reminder(mention_role_id=G), "unknown_role"),
            ("not mentionable", reminder(mention_role_id=STAFF), "unknown_role"),
        ):
            with self.subTest(name):
                self.assert_code(self.save(config), code)
                self.assertEqual(self.saved(), default_notifications())

    def test_protected_roles_are_refused_for_everyone(self) -> None:
        for role in ("org_admin", "site_admin"):
            with self.subTest(role=role):
                self.assert_code(
                    self.save(reminder(mention_role_id=STAFF), role), "unknown_role"
                )

    def test_no_server(self) -> None:
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=None)
        self.assert_code(self.save(reminder(channel_id=TEXT)), "discord_not_linked")
        self.assertEqual(self.save(reminder()).status_code, 200)
        League.objects.filter(pk=self.league.pk).update(organization=None)
        self.assert_code(
            self.save(reminder(channel_id=TEXT), "site_admin"), "discord_not_linked"
        )
        self.discord.assert_not_called()

    def test_discord_down_saves_nothing(self) -> None:
        self.fail_with = requests.ConnectionError("down")
        for config in (reminder(channel_id=TEXT), reminder(mention_role_id=PING)):
            with self.subTest(config=config):
                response = self.save(config)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["code"], "discord_unavailable")
                self.assertEqual(self.saved(), default_notifications())

    def test_unknown_channel_refreshes_the_list_once(self) -> None:
        self.assertEqual(self.save(reminder(channel_id=TEXT)).status_code, 200)
        self.assertEqual(self.fetches("channels"), 1)
        self.assert_code(self.save(reminder(channel_id=GONE)), "unknown_channel")
        self.assertEqual(self.fetches("channels"), 2)
        self.channels.append({"id": GONE, "name": "new", "type": 0})
        self.assertEqual(self.save(reminder(channel_id=GONE)).status_code, 200)
        self.assertEqual(self.fetches("channels"), 3)

    def test_unchanged_ids_are_not_checked(self) -> None:
        stored = {
            **reminder(channel_id=GONE, mention_role_id=STAFF),
            "channel_id": GONE,
        }
        self.store(stored)
        self.fail_with = requests.ConnectionError("down")
        entry = {"delivery": "channel", "custom_text": "Soon"}
        config = reminder(channel_id=GONE, mention_role_id=STAFF, **entry)
        response = self.save({**config, "channel_id": GONE})
        self.assertEqual(response.status_code, 200, response.content)
        self.discord.assert_not_called()

    def test_an_id_moved_to_another_entry_is_checked(self) -> None:
        self.store({**reminder(), "channel_id": GONE})
        self.assert_code(
            self.save({**reminder(channel_id=GONE), "channel_id": GONE}),
            "unknown_channel",
        )

    def test_ids_a_dm_reminder_cannot_use_are_dropped_unchecked(self) -> None:
        self.store(reminder(channel_id=GONE, mention_role_id=STAFF))
        config = reminder(channel_id=GONE, mention_role_id=STAFF, delivery="dm")
        self.assertEqual(self.save(config).status_code, 200)
        entry = self.saved()["messages"][0]
        self.assertEqual((entry["channel_id"], entry["mention_role_id"]), (None, None))
        self.discord.assert_not_called()

    def test_finished_season_is_refused_before_discord_is_asked(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(status="completed")
        self.assert_code(self.save(reminder(channel_id=TEXT)), "season_frozen")
        self.discord.assert_not_called()

    def test_no_transaction_is_open_while_discord_is_asked(self) -> None:
        with (
            patch(
                "seasons.services.notifications.validate_targets",
                side_effect=RuntimeError,
            ),
            patch("seasons.services.notifications.transaction.atomic") as atomic,
            self.assertRaises(RuntimeError),
        ):
            self.save(reminder(channel_id=TEXT))
        atomic.assert_not_called()


class TemplateTargetTest(TargetCase):
    def post(self, config: object) -> Response:
        return self.admin().post(
            templates_url(self.league),
            {"name": "New", "notifications": config},
            format="json",
        )

    def test_create_checks_everything(self) -> None:
        for config, code in (
            (reminder(channel_id=GONE), "unknown_channel"),
            ({**config_with(), "channel_id": GONE}, "unknown_channel"),
            (reminder(mention_role_id=STAFF), "unknown_role"),
        ):
            with self.subTest(code=code):
                self.assert_code(self.post(config), code)
        self.assertFalse(SeasonTemplate.objects.exists())
        response = self.post(reminder(channel_id=TEXT, mention_role_id=PING))
        self.assertEqual(response.status_code, 201, response.content)

    def test_put_checks_only_changed_ids(self) -> None:
        template = self.create()
        SeasonTemplate.objects.update(notifications=reminder(channel_id=GONE))
        url = template_url(self.league, template["pk"])
        for config, status in (
            (reminder(channel_id=GONE, custom_text="Soon"), 200),
            (reminder(channel_id=GONE, mention_role_id=STAFF), 400),
            (reminder(channel_id=GONE, delivery="dm"), 200),
            (reminder(channel_id=GONE), 400),
        ):
            with self.subTest(config=config):
                body = {"name": "Standard", "notifications": config}
                response = self.admin().put(url, body, format="json")
                self.assertEqual(response.status_code, status, response.content)

    def test_copies_are_not_checked(self) -> None:
        stored = reminder(channel_id=GONE, mention_role_id=STAFF)
        self.store(stored)
        self.fail_with = requests.ConnectionError("down")
        saved = self.admin().post(
            save_as_url(self.season),
            {"name": "Saved", "notifications_enabled": True},
            format="json",
        )
        self.assertEqual(saved.status_code, 201, saved.content)
        season = self.create_season(template_id=saved.json()["pk"])
        config = Season.objects.get(pk=season["pk"]).notifications
        self.assertEqual(
            NotificationConfig.model_validate(config), resolve_config(stored)
        )
        self.discord.assert_not_called()


class MentionableRoleTest(TargetCase):
    def test_answers(self) -> None:
        for role, expected in ((PING, True), (STAFF, False), (BOT, False), (G, False)):
            with self.subTest(role=role):
                self.assertIs(mentionable_role(G, role), expected)
        self.assertEqual(self.fetches("roles"), 1)
        cache.clear()
        self.fail_with = requests.ConnectionError("down")
        self.assertIsNone(mentionable_role(G, PING))
