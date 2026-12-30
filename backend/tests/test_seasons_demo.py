from datetime import timedelta
from typing import Any

from django.test import TestCase, override_settings
from django.utils import timezone

from app.models import CustomUser
from league.models import League
from org.models import Organization, OrgUser
from seasons.api_schemas import (
    MemberRefWithRole,
    ReportedGame,
    SeasonCreate,
    TeamRegistration,
)
from seasons.models import (
    LeagueSeasonSettings,
    RescheduleProposal,
    Season,
    SeasonMatch,
    SeasonTeam,
)
from seasons.services import reschedule
from seasons.services.lifecycle import create_season
from seasons.services.registration import register_team
from seasons.services.results import report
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
CAPTAINS = "demo_captains"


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


def _user(data: dict[str, Any], key: str) -> CustomUser:
    return CustomUser.objects.get(pk=data["users"][key]["pk"])


def _team(season_pk: int, captain: CustomUser) -> SeasonTeam:
    return SeasonTeam.objects.get(season_id=season_pk, captain=captain)


def _demo_counts() -> dict[str, int]:
    demo = {"league__organization_id__in": [1303, 1304]}
    return {
        "seasons": Season.objects.filter(**demo).count(),
        "teams": SeasonTeam.objects.filter(
            season__league__organization_id__in=[1303, 1304]
        ).count(),
        "matches": SeasonMatch.objects.filter(
            season__league__organization_id__in=[1303, 1304]
        ).count(),
        "proposals": RescheduleProposal.objects.filter(
            match__season__league__organization_id__in=[1303, 1304]
        ).count(),
    }


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class SeasonCaptainsDemoTests(TestCase):
    def test_captains_pks_are_reserved_range(self) -> None:
        users = DEMO_SEASON_USERS[CAPTAINS]
        self.assertEqual(len(users), 12)
        for user in users.values():
            assert user.pk is not None and user.username is not None
            self.assertTrue(13200 <= user.pk < 13250)
            self.assertTrue(user.username.startswith("demo_cap_"))
            self.assertTrue(user.nickname)
        self.assertEqual(DEMO_ORG_PKS[CAPTAINS], 1304)
        self.assertEqual(DEMO_LEAGUE_PKS[CAPTAINS], (1308, 1309))

    def test_captains_reset_shape(self) -> None:
        data = reset_season_scenario(CAPTAINS)
        winter = Season.objects.get(pk=data["season_pk"])
        self.assertEqual(winter.name, "Winter Cup")
        self.assertEqual(winter.status, "regular_season")
        self.assertEqual(winter.match_best_of, 3)
        self.assertEqual(winter.format, "double_round_robin")
        self.assertEqual(winter.teams.filter(status="approved").count(), 4)
        self.assertEqual(
            data["teams"], {"captainA": "Radiant Rush", "captainB": "Dire Wolves"}
        )
        self.assertEqual(
            set(data["users"]),
            {"admin", "staff", "captainA", "captainB", "free_player"},
        )
        captain_a = _user(data, "captainA")
        captain_b = _user(data, "captainB")
        self.assertEqual(_team(winter.pk, captain_a).members.count(), 3)
        self.assertEqual(captain_a.nickname, "Ember")
        self.assertEqual(captain_b.nickname, "Rook")
        self.assertEqual(
            data["users"]["captainA"]["username"], "demo_cap_team1_captain"
        )
        spring = Season.objects.get(pk=data["registration_season_pk"])
        self.assertEqual(spring.name, "Spring Cup")
        self.assertEqual(Organization.objects.get(pk=1304).name, "Demo Captains League")
        self.assertEqual(League.objects.get(pk=1308).name, "Demo Captains Cup")
        self.assertTrue(LeagueSeasonSettings.objects.get(league_id=1308).enabled)

    def test_report_match_is_reportable(self) -> None:
        data = reset_season_scenario(CAPTAINS)
        match = SeasonMatch.objects.get(pk=data["match_pks"]["report"])
        self.assertEqual(match.status, "scheduled")
        assert match.scheduled_at is not None
        self.assertLessEqual(match.scheduled_at, timezone.now())
        pair = {
            _team(data["season_pk"], _user(data, "captainA")).pk,
            _team(data["season_pk"], _user(data, "captainB")).pk,
        }
        self.assertEqual({match.team_a_id, match.team_b_id}, pair)

    def test_reschedule_match_accepts_proposal(self) -> None:
        data = reset_season_scenario(CAPTAINS)
        first = SeasonMatch.objects.get(pk=data["match_pks"]["report"])
        match = SeasonMatch.objects.get(pk=data["match_pks"]["reschedule"])
        self.assertEqual(
            {match.team_a_id, match.team_b_id}, {first.team_a_id, first.team_b_id}
        )
        assert match.scheduled_at is not None and match.default_slot_at is not None
        self.assertGreater(match.scheduled_at, timezone.now() + timedelta(hours=1))
        self.assertEqual(
            data["reschedule_default_slot_at"], match.default_slot_at.isoformat()
        )
        proposal = reschedule.propose(
            match,
            _user(data, "captainA"),
            match.default_slot_at + timedelta(days=1),
        )
        self.assertEqual(proposal.status, "pending")

    def test_registration_season_accepts_team(self) -> None:
        data = reset_season_scenario(CAPTAINS)
        spring = Season.objects.get(pk=data["registration_season_pk"])
        self.assertEqual(spring.status, "registration_open")
        self.assertEqual(spring.teams.count(), 0)
        team = register_team(
            spring,
            _user(data, "captainA"),
            TeamRegistration(
                name="Radiant Rush Academy",
                members=[MemberRefWithRole(user_id=data["users"]["free_player"]["pk"])],
            ),
        )
        self.assertEqual(team.status, "pending")

    def test_other_round_one_match_has_result(self) -> None:
        data = reset_season_scenario(CAPTAINS)
        others = SeasonMatch.objects.filter(
            season_id=data["season_pk"], stage="regular", round=1
        ).exclude(pk=data["match_pks"]["report"])
        self.assertTrue(others.exists())
        for match in others:
            self.assertEqual(match.status, "completed")
            self.assertIsNotNone(match.winner_id)

    def test_captains_reset_is_idempotent(self) -> None:
        first = reset_season_scenario(CAPTAINS)
        second = reset_season_scenario(CAPTAINS)
        self.assertEqual(set(first), set(second))
        self.assertEqual(first["teams"], second["teams"])
        self.assertEqual(first["users"], second["users"])

    def test_captains_reset_after_demo_run_restores_start(self) -> None:
        data = reset_season_scenario(CAPTAINS)
        match = SeasonMatch.objects.get(pk=data["match_pks"]["report"])
        assert match.team_a_id is not None and match.team_b_id is not None
        captain_a = _user(data, "captainA")
        winner = _team(data["season_pk"], captain_a).pk
        loser = match.team_b_id if match.team_a_id == winner else match.team_a_id
        report(
            match,
            captain_a,
            [
                ReportedGame(winner_team_id=winner, steam_match_id=7712345690),
                ReportedGame(winner_team_id=loser, steam_match_id=7712345691),
                ReportedGame(winner_team_id=winner, steam_match_id=7712345692),
            ],
        )
        self.assertEqual(SeasonMatch.objects.get(pk=match.pk).status, "reported")
        spring = Season.objects.get(pk=data["registration_season_pk"])
        register_team(
            spring,
            captain_a,
            TeamRegistration(
                name="Radiant Rush Academy",
                members=[MemberRefWithRole(user_id=data["users"]["free_player"]["pk"])],
            ),
        )
        again = reset_season_scenario(CAPTAINS)
        self.assertEqual(
            SeasonMatch.objects.get(pk=again["match_pks"]["report"]).status,
            "scheduled",
        )
        self.assertEqual(
            Season.objects.get(pk=again["registration_season_pk"]).teams.count(), 0
        )

    def test_auto_pk_rows_after_populate_do_not_collide(self) -> None:
        populate_seasons_data(force=True)
        user = CustomUser.objects.create(username="demo_after_populate")
        org = Organization.objects.create(name="Demo After Populate Org")
        league = League.objects.create(name="Demo After Populate", organization=org)
        self.assertGreater(user.pk, 13249)
        self.assertGreater(org.pk, 1304)
        self.assertGreater(league.pk, 1309)
        self.assertIsNone(reset_season_scenario(ORGANIZER)["season_pk"])
        self.assertIsNotNone(reset_season_scenario(CAPTAINS)["season_pk"])

    def test_populate_is_idempotent_for_demo_rows(self) -> None:
        populate_seasons_data()
        first = _demo_counts()
        populate_seasons_data()
        self.assertEqual(_demo_counts(), first)
        populate_seasons_data(force=True)
        self.assertEqual(_demo_counts(), first)
        self.assertEqual(first["seasons"], 2)

    def test_e2e_scenarios_unchanged(self) -> None:
        data = reset_season_scenario("regular")
        names = sorted(
            Season.objects.get(pk=data["season_pk"]).teams.values_list(
                "name", flat=True
            )
        )
        self.assertEqual(
            names, [f"Season Fixture Regular Team {n}" for n in range(1, 7)]
        )
