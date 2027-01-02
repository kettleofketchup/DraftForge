import datetime
from datetime import timedelta
from typing import Any

from django.utils import timezone
from rest_framework.test import APIClient
from structlog.testing import capture_logs

from league.models import League
from seasons import types
from seasons.api_schemas import SeasonConfigIn
from seasons.models import LeagueSeasonSettings, Season, SeasonLog, SeasonTemplate
from seasons.notices.config import resolve_config
from seasons.notices.schemas import (
    MessageConfig,
    NotificationConfig,
    default_notifications,
)
from seasons.services import templates
from seasons.tests.fixtures import make_org_league, make_season
from seasons.tests.test_permissions_matrix import (
    MatrixCase,
    save_as_url,
    seasons_url,
    template_url,
    templates_url,
)

CONFIG: dict[str, Any] = {
    "roster_min": 4,
    "roster_max": 8,
    "team_mmr_total_cap": 30000,
    "player_mmr_cap": 9000,
    "format": "swiss",
    "swiss_rounds": 5,
    "match_best_of": 3,
    "points_model": "three_one_zero",
    "tiebreakers": ["game_wins", "coin_flip_seed"],
    "match_weekday": 3,
    "match_time": "20:30:00",
    "timezone": "Europe/Berlin",
    "reschedule_window_days": 6,
    "playoff_size": 4,
    "playoff_best_of": 5,
}

NOTIFICATIONS: dict[str, Any] = NotificationConfig(
    enabled=False,
    messages=[
        MessageConfig(
            key="season.team_approved", enabled=False, custom_text="{team} is in"
        )
    ],
).model_dump(mode="json")


def resolved(config: object) -> dict[str, Any]:
    return resolve_config(config).model_dump(mode="json")


class TemplateCase(MatrixCase):
    def admin(self) -> APIClient:
        return self.client_for("league_admin")

    def create(self, league: League | None = None, **body: object) -> dict[str, Any]:
        response = self.admin().post(
            templates_url(league or self.league),
            {"name": "Standard", **body},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def put(self, pk: int, **body: object) -> Any:
        return self.admin().put(
            template_url(self.league, pk), {"name": "Standard", **body}, format="json"
        )

    def listed(self) -> list[dict[str, Any]]:
        response = self.admin().get(templates_url(self.league))
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["results"]

    def create_season(self, **body: object) -> dict[str, Any]:
        response = self.admin().post(seasons_url(self.league), body, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def assert_code(self, response: Any, code: str) -> None:
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["code"], code)

    def assert_config(self, data: dict[str, Any], expected: dict[str, Any]) -> None:
        self.assertEqual({k: data[k] for k in CONFIG}, expected)


class TemplateCrudTest(TemplateCase):
    def test_sample_covers_every_setting_with_a_non_default(self) -> None:
        self.assertEqual(set(CONFIG), set(SeasonConfigIn.model_fields))
        defaults = SeasonConfigIn().model_dump(mode="json")
        for field, value in CONFIG.items():
            self.assertNotEqual(value, defaults[field], field)

    def test_round_trip(self) -> None:
        with capture_logs() as logs:
            created = self.create(
                name="  Weekly swiss ",
                description="For <script>x</script>tier two",
                is_default=True,
                **CONFIG,
            )
            self.assertEqual(self.listed(), [created])
            updated = self.put(created["pk"], name="Renamed", **CONFIG)
            self.assertEqual(updated.status_code, 200, updated.content)
            self.assertEqual(self.listed(), [updated.json()])
            gone = self.admin().delete(template_url(self.league, created["pk"]))
            self.assertEqual(gone.status_code, 204)
        self.assertEqual(self.listed(), [])
        self.assert_config(created, CONFIG)
        self.assertEqual(created["league_id"], self.league.pk)
        self.assertEqual(created["name"], "Weekly swiss")
        self.assertEqual(created["description"], "For tier two")
        self.assertTrue(created["is_default"])
        self.assertEqual(updated.json()["name"], "Renamed")
        self.assert_config(updated.json(), CONFIG)
        events = [e for e in logs if e["event"].startswith("season_template_")]
        self.assertEqual(
            [e["event"] for e in events],
            [
                "season_template_created",
                "season_template_updated",
                "season_template_deleted",
            ],
        )
        for event in events:
            self.assertEqual(event["system"], "seasons")
            self.assertEqual(event["subsystem"], "templates")
            self.assertEqual(event["template_id"], created["pk"])
            self.assertEqual(event["league_id"], self.league.pk)
            self.assertEqual(event["actor_id"], self.roles["league_admin"].pk)

    def test_put_resets_omitted_fields(self) -> None:
        created = self.create(description="Old", is_default=True, **CONFIG)
        data = self.put(created["pk"]).json()
        expected = SeasonConfigIn().model_dump(mode="json")
        expected["tiebreakers"] = list(types.DEFAULT_TIEBREAKERS_ROUND_ROBIN)
        expected["timezone"] = "UTC"
        self.assert_config(data, expected)
        self.assertEqual(data["description"], "")
        self.assertFalse(data["is_default"])

    def test_name_is_required(self) -> None:
        for body in ({}, {"name": "  "}):
            with self.subTest(body=body):
                response = self.admin().post(
                    templates_url(self.league), body, format="json"
                )
                self.assert_code(response, "invalid_request")

    def test_second_default_replaces_the_first(self) -> None:
        first = self.create(name="A", is_default=True)
        second = self.create(name="B", is_default=True)
        self.assertEqual(self.default_pks(), [second["pk"]])
        self.assertEqual(
            self.put(first["pk"], name="A", is_default=True).status_code, 200
        )
        self.assertEqual(self.default_pks(), [first["pk"]])

    def test_default_of_another_league_is_untouched(self) -> None:
        _, other = make_org_league()
        foreign = SeasonTemplate.objects.create(
            league=other, name="Foreign", is_default=True
        )
        self.create(is_default=True)
        foreign.refresh_from_db()
        self.assertTrue(foreign.is_default)

    def default_pks(self) -> list[int]:
        return list(
            SeasonTemplate.objects.filter(
                league=self.league, is_default=True
            ).values_list("pk", flat=True)
        )

    def test_limit(self) -> None:
        SeasonTemplate.objects.bulk_create(
            SeasonTemplate(league=self.league, name=f"T{n}")
            for n in range(templates.TEMPLATE_LIMIT - 1)
        )
        self.create(name="Fiftieth")
        response = self.admin().post(
            templates_url(self.league), {"name": "One more"}, format="json"
        )
        self.assert_code(response, "template_limit")
        response = self.admin().post(
            save_as_url(make_season(self.league)),
            {"name": "Saved", "notifications_enabled": True},
            format="json",
        )
        self.assert_code(response, "template_limit")
        self.assertEqual(SeasonTemplate.objects.filter(league=self.league).count(), 50)

    def test_name_clash(self) -> None:
        self.create(name="Taken")
        other = self.create(name="Other")
        client = self.admin()
        body = {"name": "Taken", "is_default": True}
        for response in (
            client.post(templates_url(self.league), body, format="json"),
            client.put(template_url(self.league, other["pk"]), body, format="json"),
            client.post(
                save_as_url(make_season(self.league)),
                {**body, "notifications_enabled": True},
                format="json",
            ),
        ):
            self.assert_code(response, "template_name_taken")
        self.assertEqual(self.default_pks(), [])

    def test_omitted_tiebreakers_follow_the_format(self) -> None:
        swiss = self.create(name="Swiss", format="swiss", swiss_rounds=3)
        robin = self.create(name="Robin", format="double_round_robin")
        self.assertEqual(swiss["tiebreakers"], list(types.DEFAULT_TIEBREAKERS_SWISS))
        self.assertEqual(
            robin["tiebreakers"], list(types.DEFAULT_TIEBREAKERS_ROUND_ROBIN)
        )

    def test_omitted_timezone_is_the_league_timezone(self) -> None:
        League.objects.filter(pk=self.league.pk).update(timezone="Asia/Tokyo")
        self.assertEqual(self.create()["timezone"], "Asia/Tokyo")

    def test_invalid_config_refused(self) -> None:
        pk = self.create()["pk"]
        for body, code in (
            ({"format": "swiss"}, "swiss_rounds_required"),
            ({"roster_min": 6, "roster_max": 5}, "invalid_roster_size"),
        ):
            with self.subTest(code=code):
                response = self.admin().post(
                    templates_url(self.league), {"name": "Bad", **body}, format="json"
                )
                self.assert_code(response, code)
                self.assert_code(self.put(pk, **body), code)

    def test_another_leagues_template_is_404(self) -> None:
        _, other = make_org_league()
        foreign = SeasonTemplate.objects.create(league=other, name="Foreign")
        self.assertEqual(self.put(foreign.pk).status_code, 404)
        response = self.admin().delete(template_url(self.league, foreign.pk))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(SeasonTemplate.objects.filter(pk=foreign.pk).exists())
        self.assertEqual(self.listed(), [])

    def test_seasons_off_reads_but_does_not_write(self) -> None:
        pk = self.create()["pk"]
        season = make_season(self.league, status="registration_open")
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        self.assertEqual([t["pk"] for t in self.listed()], [pk])
        client = self.admin()
        for response in (
            client.post(templates_url(self.league), {"name": "N"}, format="json"),
            self.put(pk, name="N"),
            client.delete(template_url(self.league, pk)),
            client.post(
                save_as_url(season),
                {"name": "N", "notifications_enabled": True},
                format="json",
            ),
        ):
            self.assertEqual(response.status_code, 404)
        self.assertEqual(
            list(SeasonTemplate.objects.values_list("name", flat=True)), ["Standard"]
        )


class TemplateNotificationsWriteTest(TemplateCase):
    def stored(self, pk: int) -> dict[str, Any]:
        return SeasonTemplate.objects.get(pk=pk).notifications

    def test_post_stores_the_sent_config(self) -> None:
        created = self.create(notifications=NOTIFICATIONS)
        self.assertEqual(self.stored(created["pk"]), NOTIFICATIONS)
        self.assertEqual(created["notifications"], resolved(NOTIFICATIONS))

    def test_post_without_a_config_stores_the_defaults(self) -> None:
        omitted = self.create(name="Omitted")
        null = self.create(name="Null", notifications=None)
        for created in (omitted, null):
            self.assertEqual(self.stored(created["pk"]), default_notifications())

    def test_put_stores_the_sent_config(self) -> None:
        pk = self.create()["pk"]
        response = self.put(pk, notifications=NOTIFICATIONS)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.stored(pk), NOTIFICATIONS)
        self.assertEqual(response.json()["notifications"], resolved(NOTIFICATIONS))

    def test_put_without_a_config_keeps_it(self) -> None:
        pk = self.create(notifications=NOTIFICATIONS)["pk"]
        for body in ({}, {"notifications": None}):
            with self.subTest(body=body):
                response = self.put(pk, **body)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(self.stored(pk), NOTIFICATIONS)

    def test_invalid_text_is_refused_and_not_stored(self) -> None:
        pk = self.create(notifications=NOTIFICATIONS)["pk"]
        bad = {
            **NOTIFICATIONS,
            "messages": [{"key": "season.team_approved", "custom_text": "{match}"}],
        }
        self.assert_code(self.put(pk, notifications=bad), "invalid_request")
        self.assertEqual(self.stored(pk), NOTIFICATIONS)
        response = self.admin().post(
            templates_url(self.league),
            {"name": "Bad", "notifications": bad},
            format="json",
        )
        self.assert_code(response, "invalid_request")
        self.assertEqual(SeasonTemplate.objects.count(), 1)


class SaveAsTemplateTest(TemplateCase):
    def test_copies_settings_and_not_dates(self) -> None:
        now = timezone.now()
        season = self.create_season(
            name="Spring",
            description="Season text",
            season_starts_at=(now + timedelta(days=9)).isoformat(),
            **CONFIG,
        )
        row = Season.objects.get(pk=season["pk"])
        response = self.admin().post(
            save_as_url(row),
            {
                "name": "From spring",
                "description": "Mine",
                "is_default": True,
                "notifications_enabled": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()
        self.assert_config(data, CONFIG)
        self.assertEqual(
            (data["name"], data["description"], data["is_default"]),
            ("From spring", "Mine", True),
        )
        self.assertNotIn("season_starts_at", data)
        self.assertEqual(self.listed(), [data])


class SeasonFromTemplateTest(TemplateCase):
    def setUp(self) -> None:
        self.template = self.create(name="Base", description="Template text", **CONFIG)

    def test_request_wins_over_the_template(self) -> None:
        data = self.create_season(template_id=self.template["pk"], roster_max=9)
        self.assert_config(data, {**CONFIG, "roster_max": 9})
        self.assertEqual(data["name"], "Season 1")
        self.assertEqual(data["description"], "")

    def test_request_can_set_a_default_or_null_over_the_template(self) -> None:
        data = self.create_season(
            template_id=self.template["pk"],
            roster_max=7,
            player_mmr_cap=None,
        )
        self.assert_config(data, {**CONFIG, "roster_max": 7, "player_mmr_cap": None})

    def test_changed_format_gets_its_own_tiebreakers(self) -> None:
        data = self.create_season(
            template_id=self.template["pk"], format="single_round_robin"
        )
        self.assertEqual(
            data["tiebreakers"], list(types.DEFAULT_TIEBREAKERS_ROUND_ROBIN)
        )

    def test_same_format_keeps_the_template_tiebreakers(self) -> None:
        data = self.create_season(template_id=self.template["pk"], format="swiss")
        self.assertEqual(data["tiebreakers"], CONFIG["tiebreakers"])

    def test_later_template_changes_do_not_reach_the_season(self) -> None:
        season = self.create_season(template_id=self.template["pk"])
        self.assertEqual(self.put(self.template["pk"]).status_code, 200)
        row = Season.objects.get(pk=season["pk"])
        self.assertEqual(row.roster_max, CONFIG["roster_max"])
        self.assertEqual(row.match_time, datetime.time(20, 30))
        self.admin().delete(template_url(self.league, self.template["pk"]))
        row.refresh_from_db()
        self.assertEqual(row.tiebreakers, CONFIG["tiebreakers"])

    def test_created_log_names_the_template(self) -> None:
        for body, details in (
            (
                {"template_id": self.template["pk"]},
                {"template_id": self.template["pk"], "template_name": "Base"},
            ),
            ({"template_id": None}, {}),
            ({}, {}),
        ):
            with self.subTest(body=body):
                season = self.create_season(**body)
                entry = SeasonLog.objects.get(
                    season_id=season["pk"], action="season_created"
                )
                self.assertEqual(entry.details, details)

    def test_default_template_is_not_applied_unasked(self) -> None:
        self.put(self.template["pk"], is_default=True, **CONFIG)
        self.assertEqual(self.create_season()["roster_max"], 7)

    def test_unknown_template(self) -> None:
        _, other = make_org_league()
        foreign = SeasonTemplate.objects.create(league=other, name="Foreign")
        for pk in (foreign.pk, 999999):
            with self.subTest(pk=pk):
                response = self.admin().post(
                    seasons_url(self.league), {"template_id": pk}, format="json"
                )
                self.assert_code(response, "unknown_template")
        self.assertFalse(Season.objects.filter(league=self.league).exists())
