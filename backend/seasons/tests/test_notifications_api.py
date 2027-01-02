import json
from typing import Any

from django.utils import timezone
from structlog.testing import capture_logs

from league.models import League
from notifications.policy import update_policy
from notifications.registry import GroupKey, MessageKey
from seasons.api_schemas import NotificationOptionsOut, SeasonNotificationsOut
from seasons.models import LeagueSeasonSettings, Season, SeasonLog, SeasonTemplate
from seasons.notices.catalog import CATALOG
from seasons.notices.config import resolve_config
from seasons.notices.schemas import (
    SCHEMA_VERSION,
    NoticeFacts,
    default_notifications,
    disabled_notifications,
)
from seasons.services.notifications import notification_catalog
from seasons.tests.fixtures import make_notice, make_season
from seasons.tests.test_permissions_matrix import (
    notification_options_url,
    notifications_url,
    save_as_url,
    season_url,
    seasons_url,
)
from seasons.tests.test_templates_api import TemplateCase

KEYS: list[str] = [spec.key for spec in CATALOG]
APPROVED = MessageKey.SEASON_TEAM_APPROVED.value
REVIEW = MessageKey.SEASON_RESULT_REVIEW.value
SECRET = "Meet in the lobby {season}"


def config_with(
    enabled: bool = True, **messages: dict[str, object]
) -> dict[str, object]:
    return {
        "schema_version": SCHEMA_VERSION,
        "enabled": enabled,
        "messages": [
            {"key": key.replace("__", "."), **fields}
            for key, fields in messages.items()
        ],
    }


CUSTOM = config_with(
    season__team_approved={"enabled": False},
    season__result_review={"custom_text": SECRET},
)


def resolved(stored: object) -> dict[str, Any]:
    return resolve_config(stored).model_dump(mode="json")


class NotificationOptionsTest(TemplateCase):
    def options(self, league: League | None = None) -> dict[str, Any]:
        response = self.admin().get(notification_options_url(league or self.league))
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def mutable_groups(self) -> set[str]:
        return {i["group"] for i in self.options()["catalog"] if i["mutable"]}

    def test_every_message_with_its_flags(self) -> None:
        data = self.options()
        NotificationOptionsOut.model_validate(data)
        self.assertEqual([item["key"] for item in data["catalog"]], KEYS)
        for item, spec in zip(data["catalog"], CATALOG, strict=True):
            self.assertEqual(item["options"], list(spec.options))
            self.assertEqual(item["placeholders"], list(spec.placeholders))
        self.assertEqual(data["catalog"][0]["label"], "Team approved")
        self.assertEqual(
            data["catalog"][0]["description"], "Your team was approved for a season."
        )
        self.assertEqual(data["catalog"][0]["group"], "season_actions")
        self.assertEqual(data["defaults"], resolved(default_notifications()))
        self.assertFalse(data["discord_linked"])

    def test_organization_policy_decides_what_is_mutable(self) -> None:
        self.assertEqual(self.mutable_groups(), {"season_updates"})
        update_policy(
            self.org, actor=None, opt_out_groups=[GroupKey.SEASON_ACTIONS.value]
        )
        self.assertEqual(self.mutable_groups(), {"season_actions"})
        update_policy(self.org, actor=None, opt_out_groups=[])
        self.assertEqual(self.mutable_groups(), set())

    def test_league_without_an_organization_gets_the_registry_defaults(self) -> None:
        update_policy(
            self.org, actor=None, opt_out_groups=[GroupKey.SEASON_ACTIONS.value]
        )
        self.assertEqual([item.key for item in notification_catalog(None)], KEYS)
        self.assertEqual(
            {item.group for item in notification_catalog(None) if item.mutable},
            {"season_updates"},
        )
        League.objects.filter(pk=self.league.pk).update(organization=None)
        response = self.client_for("site_admin").get(
            notification_options_url(self.league)
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            {i["group"] for i in response.json()["catalog"] if i["mutable"]},
            {"season_updates"},
        )

    def test_works_while_seasons_are_off(self) -> None:
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        self.assertEqual(len(self.options()["catalog"]), len(CATALOG))


class SeasonNotificationsTest(TemplateCase):
    def setUp(self) -> None:
        self.season = make_season(
            self.league, status="regular_season", notifications=default_notifications()
        )

    def read(self, season: Season | None = None) -> dict[str, Any]:
        response = self.admin().get(notifications_url(season or self.season))
        self.assertEqual(response.status_code, 200, response.content)
        SeasonNotificationsOut.model_validate(response.json())
        return response.json()["config"]

    def write(self, config: object) -> Any:
        return self.admin().put(notifications_url(self.season), config, format="json")

    def stored(self) -> dict[str, Any]:
        return Season.objects.get(pk=self.season.pk).notifications

    def logs(self) -> list[dict[str, Any]]:
        return [
            entry.details
            for entry in SeasonLog.objects.filter(
                season=self.season, action="season_updated"
            ).order_by("pk")
        ]

    def test_get_returns_every_message(self) -> None:
        config = self.read()
        self.assertTrue(config["enabled"])
        self.assertEqual([m["key"] for m in config["messages"]], KEYS)

    def test_put_stores_what_get_returned(self) -> None:
        config = self.read()
        config["messages"][0]["enabled"] = False
        config["messages"][0]["custom_text"] = "  Hello {team} "
        response = self.write(config)
        self.assertEqual(response.status_code, 200, response.content)
        config["messages"][0]["custom_text"] = "Hello {team}"
        self.assertEqual(response.json(), {"config": config, "problems": []})
        self.assertEqual(self.read(), config)
        again = self.write(self.read())
        self.assertEqual(again.json()["config"], config)
        self.assertEqual(len(self.logs()), 1)

    def test_failed_posts_are_listed(self) -> None:
        now = timezone.now()
        notice = make_notice(
            self.season,
            "season.match_reminder",
            NoticeFacts(),
            now=now,
            channel_state="uncertain",
            finished_at=now,
        )
        for response in (
            self.admin().get(notifications_url(self.season)),
            self.write(CUSTOM),
        ):
            data = SeasonNotificationsOut.model_validate(response.json())
            (problem,) = data.problems
            self.assertEqual(problem.message_key, notice.message_key)
            self.assertEqual((problem.reason, problem.at), ("uncertain", now))

    def test_put_replaces_the_whole_config(self) -> None:
        self.write(CUSTOM)
        self.assertEqual(self.read(), resolved(CUSTOM))
        self.write(config_with())
        self.assertEqual(self.read(), resolved(default_notifications()))

    def test_invalid_config_is_refused_and_not_stored(self) -> None:
        def text(value: str) -> dict[str, object]:
            return config_with(season__team_approved={"custom_text": value})

        for name, config, code in (
            ("list", [], "invalid_request"),
            ("extra key", {**config_with(), "surprise": 1}, "invalid_request"),
            ("version", {**config_with(), "schema_version": 2}, "invalid_request"),
            ("message", config_with(season__unknown={}), "invalid_request"),
            ("placeholder", text("{new_time}"), "invalid_request"),
            ("brace", text("{team"), "invalid_request"),
            ("length", text("x" * 501), "too_long"),
            (
                "recipients",
                config_with(season__team_approved={"recipients": "roster"}),
                "invalid_request",
            ),
            (
                "lead time",
                config_with(season__match_reminder={"lead_minutes": [17]}),
                "invalid_request",
            ),
        ):
            with self.subTest(name):
                self.assert_code(self.write(config), code)
        self.assertEqual(self.stored(), default_notifications())
        self.assertEqual(self.logs(), [])

    def test_finished_seasons_are_frozen_but_readable(self) -> None:
        for status in ("completed", "cancelled"):
            with self.subTest(status=status):
                Season.objects.filter(pk=self.season.pk).update(status=status)
                self.assert_code(self.write(CUSTOM), "season_frozen")
                self.assertEqual(self.read(), resolved(default_notifications()))

    def test_every_other_status_is_editable(self) -> None:
        for status in (
            "draft",
            "registration_open",
            "registration_closed",
            "regular_season",
            "playoffs",
        ):
            with self.subTest(status=status):
                Season.objects.filter(pk=self.season.pk).update(status=status)
                self.assertEqual(self.write(CUSTOM).status_code, 200)

    def test_seasons_off_reads_but_does_not_write(self) -> None:
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        self.assertEqual(self.write(CUSTOM).status_code, 404)
        self.assertEqual(self.read(), resolved(default_notifications()))

    def test_logs_name_the_changed_messages_and_never_the_text(self) -> None:
        with capture_logs() as logs:
            self.write(CUSTOM)
            self.write({**CUSTOM, "enabled": False})
        self.assertEqual(
            self.logs(),
            [
                {"fields": ["notifications"], "messages": [APPROVED, REVIEW]},
                {"fields": ["notifications"], "messages": []},
            ],
        )
        events = [e for e in logs if e["event"] == "season_notifications_updated"]
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["system"], "seasons")
        self.assertEqual(events[0]["subsystem"], "notifications")
        self.assertEqual(events[0]["messages"], [APPROVED, REVIEW])
        self.assertNotIn("Meet in the lobby", json.dumps(logs, default=str))

    def test_an_unreadable_config_can_be_replaced(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(notifications={})
        config = self.read()
        self.assertFalse(config["enabled"])
        self.assertEqual(self.write(config).status_code, 200)
        self.assertEqual(self.stored(), config)

    def test_season_detail_does_not_carry_the_config(self) -> None:
        data = self.admin().get(season_url(self.season)).json()
        self.assertNotIn("notifications", data)


class TemplateNotificationsTest(TemplateCase):
    def season_config(self, pk: int) -> dict[str, Any]:
        return resolved(Season.objects.get(pk=pk).notifications)

    def set_config(self, template_pk: int, config: dict[str, Any]) -> None:
        SeasonTemplate.objects.filter(pk=template_pk).update(notifications=config)

    def save_as(self, season: Season, **body: object) -> Any:
        return self.admin().post(
            save_as_url(season), {"name": "Saved", **body}, format="json"
        )

    def test_season_copies_the_template_config(self) -> None:
        template = self.create()
        self.assertEqual(template["notifications"], resolved(default_notifications()))
        self.set_config(template["pk"], CUSTOM)
        season = self.create_season(template_id=template["pk"])
        self.set_config(template["pk"], disabled_notifications())
        self.assertEqual(self.season_config(season["pk"]), resolved(CUSTOM))

    def test_season_without_a_template_gets_the_defaults(self) -> None:
        template = self.create(is_default=True)
        self.set_config(template["pk"], disabled_notifications())
        season = self.create_season()
        self.assertEqual(
            self.season_config(season["pk"]), resolved(default_notifications())
        )

    def test_create_body_does_not_take_a_config(self) -> None:
        response = self.admin().post(
            seasons_url(self.league),
            {"notifications": CUSTOM},
            format="json",
        )
        self.assert_code(response, "invalid_request")

    def test_template_put_keeps_the_config(self) -> None:
        template = self.create()
        self.set_config(template["pk"], CUSTOM)
        response = self.put(template["pk"], roster_max=9)
        self.assertEqual(response.json()["notifications"], resolved(CUSTOM))
        self.assertEqual(
            SeasonTemplate.objects.get(pk=template["pk"]).notifications, CUSTOM
        )

    def test_save_as_requires_the_switch(self) -> None:
        season = make_season(self.league)
        self.assert_code(self.save_as(season), "invalid_request")
        for value in (None, "true", 1):
            with self.subTest(value=value):
                self.assert_code(
                    self.save_as(season, notifications_enabled=value),
                    "invalid_request",
                )

    def test_save_as_sets_only_the_switch(self) -> None:
        season = make_season(self.league, notifications={**CUSTOM, "enabled": False})
        response = self.save_as(season, notifications_enabled=True)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["notifications"], resolved(CUSTOM))
        self.assertFalse(self.season_config(season.pk)["enabled"])

    def test_season_from_before_the_feature(self) -> None:
        old = make_season(self.league, notifications=disabled_notifications())
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                saved = self.save_as(
                    old, name=f"Saved {enabled}", notifications_enabled=enabled
                ).json()
                season = self.create_season(template_id=saved["pk"])
                self.assertEqual(
                    self.season_config(season["pk"]),
                    {**resolved(default_notifications()), "enabled": enabled},
                )
