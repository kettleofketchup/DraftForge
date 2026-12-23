from seasons.models import Division, LeagueSeasonSettings, Season, SeasonMatch
from seasons.services.withdrawal import withdraw_team
from seasons.tests.fixtures import (
    complete_round,
    make_closed_season,
    make_org_member,
    make_team,
    start_season,
)
from seasons.tests.test_results_api import ResultsBase


def standings_url(season: Season) -> str:
    return f"/api/seasons/{season.pk}/standings/"


class StandingsApiTest(ResultsBase):
    def test_public_standings_per_division(self) -> None:
        season, upper = make_closed_season(self.org, self.league, 3)
        lower_div = Division.objects.create(season=season, name="Lower", order=1)
        lower = [
            make_team(season, make_org_member(self.org), division=lower_div)
            for _ in range(2)
        ]
        start_season(season)
        season.refresh_from_db()
        complete_round(season, 1)
        response = self.client_for(None).get(standings_url(season))
        self.assert_code(response, 200)
        divisions = response.json()["divisions"]
        default = season.divisions.get(is_default=True)
        self.assertEqual(
            [d["division_id"] for d in divisions], [default.pk, lower_div.pk]
        )
        self.assertEqual(
            {r["team"]["pk"] for r in divisions[0]["rows"]}, {t.pk for t in upper}
        )
        self.assertEqual(
            {r["team"]["pk"] for r in divisions[1]["rows"]}, {t.pk for t in lower}
        )
        top = divisions[1]["rows"][0]
        played = SeasonMatch.objects.get(division=lower_div, round=1)
        self.assertEqual(top["team"]["pk"], played.team_a_id)
        self.assertEqual(
            (top["rank"], top["played"], top["wins"], top["points"]), (1, 1, 1, 2)
        )
        self.assertEqual([r["rank"] for r in divisions[0]["rows"]], [1, 2, 3])
        self.assertEqual(sum(r["byes"] for r in divisions[0]["rows"]), 3)

    def test_withdrawn_flagged_and_last(self) -> None:
        season, teams = self.started(4)
        complete_round(season, 1)
        winner = SeasonMatch.objects.filter(season=season, round=1).first()
        assert winner is not None and winner.team_a is not None
        withdraw_team(winner.team_a, self.admin)
        rows = (
            self.client_for(None)
            .get(standings_url(season))
            .json()["divisions"][0]["rows"]
        )
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[-1]["team"]["pk"], winner.team_a_id)
        self.assertTrue(rows[-1]["withdrawn"])
        self.assertEqual(rows[-1]["team"]["status"], "withdrawn")
        self.assertFalse(any(r["withdrawn"] for r in rows[:-1]))

    def test_draft_404(self) -> None:
        season, _ = make_closed_season(self.org, self.league, 2)
        Season.objects.filter(pk=season.pk).update(status="draft")
        self.assert_code(self.client_for(None).get(standings_url(season)), 404)
        self.assert_code(self.client_for(self.staff).get(standings_url(season)), 404)
        self.assert_code(self.client_for(self.admin).get(standings_url(season)), 200)

    def test_standings_survive_disable(self) -> None:
        season, _ = self.started(4)
        complete_round(season, 1)
        LeagueSeasonSettings.objects.filter(league=self.league).update(enabled=False)
        response = self.client_for(None).get(standings_url(season))
        self.assert_code(response, 200)
        self.assertEqual(len(response.json()["divisions"][0]["rows"]), 4)

    def test_before_start_lists_approved_teams_with_zeros(self) -> None:
        season, teams = make_closed_season(self.org, self.league, 3)
        rows = (
            self.client_for(None)
            .get(standings_url(season))
            .json()["divisions"][0]["rows"]
        )
        self.assertEqual({r["team"]["pk"] for r in rows}, {t.pk for t in teams})
        self.assertTrue(all(r["played"] == 0 and r["points"] == 0 for r in rows))
