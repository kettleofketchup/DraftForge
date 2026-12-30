from django.test import TestCase, override_settings

from app.models import CustomUser
from league.models import League
from org.models import Organization, OrgUser
from seasons.api_schemas import SeasonCreate
from seasons.models import LeagueSeasonSettings, Season
from seasons.services.lifecycle import create_season
from tests.data.seasons import (
    DEMO_LEAGUE_PKS,
    DEMO_ORG_PKS,
    DEMO_SEASON_DISABLED_LEAGUES,
    DEMO_SEASON_LEAGUES,
    DEMO_SEASON_ORGS,
    DEMO_SEASON_USERS,
)
from tests.populate.seasons import populate_seasons_data, reset_season_scenario

ORGANIZER = "demo_organizer"


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class SeasonDemoDataTests(TestCase):
    def test_demo_pks_are_reserved_range(self) -> None:
        users = DEMO_SEASON_USERS[ORGANIZER]
        self.assertEqual(len(users), 10)
        for user in users.values():
            assert user.pk is not None and user.username is not None
            self.assertTrue(13150 <= user.pk < 13200)
            self.assertTrue(user.username.startswith("demo_org_"))
            self.assertTrue(user.nickname)
        self.assertEqual(DEMO_ORG_PKS[ORGANIZER], 1303)
        self.assertEqual(DEMO_SEASON_ORGS[ORGANIZER].pk, 1303)
        self.assertEqual(DEMO_LEAGUE_PKS[ORGANIZER], (1306, 1307))
        self.assertEqual(DEMO_SEASON_LEAGUES[ORGANIZER].pk, 1306)
        self.assertEqual(DEMO_SEASON_DISABLED_LEAGUES[ORGANIZER].pk, 1307)

    def test_organizer_reset(self) -> None:
        data = reset_season_scenario(ORGANIZER)
        self.assertIsNone(data["season_pk"])
        self.assertEqual(data["league_pk"], 1306)
        self.assertEqual(data["disabled_league_pk"], 1307)
        self.assertFalse(
            LeagueSeasonSettings.objects.get(league_id=data["league_pk"]).enabled
        )
        self.assertEqual(Season.objects.filter(league_id=data["league_pk"]).count(), 0)
        member_pks = set(
            OrgUser.objects.filter(organization_id=1303, is_active=True).values_list(
                "user_id", flat=True
            )
        )
        self.assertTrue(
            {u.pk for u in DEMO_SEASON_USERS[ORGANIZER].values()} <= member_pks
        )
        self.assertEqual(
            set(data["users"]),
            {
                "admin",
                "staff",
                "team1_captain",
                "team2_captain",
                "team3_captain",
                "team4_captain",
            },
        )
        captain = data["users"]["team1_captain"]
        self.assertEqual(captain["nickname"], "Ember")
        self.assertEqual(captain["username"], "demo_org_team1_captain")
        self.assertEqual(CustomUser.objects.get(pk=captain["pk"]).nickname, "Ember")
        self.assertEqual(Organization.objects.get(pk=1303).name, "Demo Gaming League")
        self.assertEqual(League.objects.get(pk=1306).name, "Demo Weekly League")

    def test_organizer_reset_is_idempotent(self) -> None:
        first = reset_season_scenario(ORGANIZER)
        second = reset_season_scenario(ORGANIZER)
        self.assertEqual(first, second)

    def test_organizer_reset_after_demo_run_restores_start(self) -> None:
        data = reset_season_scenario(ORGANIZER)
        league = League.objects.get(pk=data["league_pk"])
        settings = LeagueSeasonSettings.objects.get(league=league)
        settings.enabled = True
        settings.save()
        admin = CustomUser.objects.get(pk=data["users"]["admin"]["pk"])
        create_season(league, admin, SeasonCreate(name="Winter Season", timezone="UTC"))
        self.assertEqual(Season.objects.filter(league=league).count(), 1)
        again = reset_season_scenario(ORGANIZER)
        self.assertIsNone(again["season_pk"])
        self.assertFalse(LeagueSeasonSettings.objects.get(league=league).enabled)
        self.assertEqual(Season.objects.filter(league=league).count(), 0)

    @override_settings(ROOT_URLCONF="tests.urls")
    def test_reset_endpoint_accepts_demo_organizer(self) -> None:
        response = self.client.post(
            "/seasons/reset/",
            {"scenario": ORGANIZER},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["season_pk"])
        bad = self.client.post(
            "/seasons/reset/",
            {"scenario": "demo_nope"},
            content_type="application/json",
        )
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json(), {"code": "unknown_season_scenario"})

    def test_populate_creates_demo_rows(self) -> None:
        populate_seasons_data(force=True)
        self.assertTrue(Organization.objects.filter(pk=1303).exists())
        self.assertEqual(
            set(
                League.objects.filter(pk__in=(1306, 1307)).values_list("pk", flat=True)
            ),
            {1306, 1307},
        )
