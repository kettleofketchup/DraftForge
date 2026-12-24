from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from app.models import CustomUser
from tournament.models import Game, GameLineupRevision, Team
from tournament.models.game_lineup import LineupKind, LineupStatus
from tournament.models.team_log import TeamLogVia
from tournament.services.game_lineup import correct_game_lineup, lock_game_lineup
from tournament.services.team_management import rename
from tournament.tests.game_lineup_fixtures import LineupFixture, latest_state

PRIVATE_KEYS = {"actor_id", "reason", "password"}
LINEUP_TABLES = ("tournament_gamelineuprevision", "tournament_teamstate")


def _keys(value: object) -> set[str]:
    if isinstance(value, dict):
        found = set(value)
        for item in value.values():
            found |= _keys(item)
        return found
    if isinstance(value, list):
        return set().union(*(_keys(item) for item in value)) if value else set()
    return set()


@override_settings(CACHEOPS_ENABLED=False)
class GameLineupWriteApiTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("gla")
        self.game = self.fx.game()
        self.client = APIClient()
        self.org_staff = CustomUser.objects.create_user(username="gla-org-staff")
        self.fx.org.staff.add(self.org_staff)

    def post(
        self, action: str, body: dict[str, object], user: CustomUser | None
    ) -> object:
        self.client.force_authenticate(user)
        return self.client.post(
            f"/api/game/{self.game.pk}/lineup/{action}/", body, format="json"
        )

    def test_staff_lock_returns_lineup_and_game(self) -> None:
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            response = self.post("lock", {"expected_version": 0}, self.org_staff)
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(set(body), {"lineup", "game"})
        lineup = body["lineup"]
        self.assertEqual(lineup["version"], 1)
        self.assertEqual(lineup["kind"], LineupKind.EXPLICIT_LOCK)
        self.assertEqual(lineup["actor_id"], self.org_staff.pk)
        self.assertEqual(
            lineup["radiant_state_id"], str(latest_state(self.fx.teams[0].pk).pk)
        )
        game = body["game"]
        self.assertEqual(game["lineup"]["status"], LineupStatus.LOCKED)
        self.assertEqual(game["lineup"]["active_revision_id"], lineup["id"])
        self.assertEqual(game["lineup"]["radiant"]["name"], "gla team 0")
        self.assertEqual(
            game["live_team_ids"],
            {
                "radiant": self.fx.teams[0].pk,
                "dire": self.fx.teams[1].pk,
                "winning": None,
            },
        )
        self.assertEqual(len(callbacks), 1)

    def test_captain_and_anonymous_cannot_write(self) -> None:
        captain = self.fx.teams[0].captain
        self.assertEqual(
            self.post("lock", {"expected_version": 0}, captain).status_code, 403
        )
        self.assertIn(
            self.post("lock", {"expected_version": 0}, None).status_code, (401, 403)
        )
        self.assertEqual(
            self.post(
                "correct", {"expected_version": 0, "reason": "x"}, captain
            ).status_code,
            403,
        )
        self.assertFalse(GameLineupRevision.objects.exists())

    def test_other_org_staff_cannot_write(self) -> None:
        other = CustomUser.objects.create_user(username="gla-other")
        other_org = type(self.fx.org).objects.create(name="gla other")
        other_org.staff.add(other)
        self.assertEqual(
            self.post("lock", {"expected_version": 0}, other).status_code, 403
        )

    def test_stale_version_conflicts(self) -> None:
        response = self.post("lock", {"expected_version": 4}, self.org_staff)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "stale_lineup_version")

    def test_missing_game_is_404(self) -> None:
        self.client.force_authenticate(self.org_staff)
        response = self.client.post(
            "/api/game/999999/lineup/lock/", {"expected_version": 0}, format="json"
        )
        self.assertEqual(response.status_code, 404)

    def test_body_validation(self) -> None:
        self.assertEqual(self.post("lock", {}, self.org_staff).status_code, 400)
        response = self.post("correct", {"expected_version": 0}, self.org_staff)
        self.assertEqual(response.status_code, 400)
        self.assertIn("reason", response.json())

    def test_bye_lock_requires_both_teams(self) -> None:
        self.game = self.fx.game(dire_team=None, position=2)
        response = self.post("lock", {"expected_version": 0}, self.org_staff)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "lineup_requires_both_teams")

    def test_correction_appends_and_hides_reason_from_public(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.org_staff.pk)
        response = self.post(
            "correct",
            {
                "expected_version": 1,
                "reason": "Wrong opponent",
                "dire_team_id": self.fx.teams[2].pk,
            },
            self.org_staff,
        )
        self.assertEqual(response.status_code, 200, response.content)
        lineup = response.json()["lineup"]
        self.assertEqual(lineup["version"], 2)
        self.assertEqual(lineup["reason"], "Wrong opponent")
        self.assertEqual(lineup["dire_team_identity_id"], self.fx.teams[2].pk)
        self.assertIsNotNone(lineup["previous_revision_id"])
        self.client.force_authenticate(None)
        public = self.client.get(f"/api/game/{self.game.pk}/lineup/history/").json()
        self.assertEqual([r["version"] for r in public["revisions"]], [2, 1])
        self.assertFalse(_keys(public) & PRIVATE_KEYS)


@override_settings(CACHEOPS_ENABLED=False)
class TournamentlessGameLineupTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("glt")
        self.other = LineupFixture("glt-other")
        self.game = Game.objects.create(
            league=self.fx.league,
            radiant_team=self.fx.teams[0],
            dire_team=self.fx.teams[1],
        )
        self.league_staff = CustomUser.objects.create_user(username="glt-league-staff")
        self.fx.org.staff.add(self.league_staff)
        self.client = APIClient()
        self.client.force_authenticate(self.league_staff)

    def correct(self, game: Game, version: int, **teams: int) -> object:
        return self.client.post(
            f"/api/game/{game.pk}/lineup/correct/",
            {"expected_version": version, "reason": "Wrong opponent", **teams},
            format="json",
        )

    def test_league_staff_correct_with_a_team_from_the_league(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        response = self.correct(self.game, 1, dire_team_id=self.fx.teams[2].pk)
        self.assertEqual(response.status_code, 200, response.content)
        lineup = response.json()["lineup"]
        self.assertEqual(lineup["dire_team_identity_id"], self.fx.teams[2].pk)
        self.assertEqual(
            lineup["scope"],
            {
                "organization_id": self.fx.org.pk,
                "league_id": self.fx.league.pk,
                "tournament_id": None,
            },
        )

    def test_correction_refuses_a_team_from_another_organization(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        response = self.correct(self.game, 1, dire_team_id=self.other.teams[0].pk)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["code"], "team_not_in_league")
        self.assertEqual(
            response.json()["details"]["team_ids"], [str(self.other.teams[0].pk)]
        )
        self.game.refresh_from_db()
        self.assertEqual(self.game.dire_team_id, self.fx.teams[1].pk)
        self.assertEqual(GameLineupRevision.objects.count(), 1)

    def test_correction_refuses_a_team_outside_any_tournament(self) -> None:
        loose = Team.objects.create(name="glt loose")
        response = self.correct(self.game, 0, radiant_team_id=loose.pk)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["code"], "team_not_in_league")
        self.assertFalse(GameLineupRevision.objects.exists())

    def test_lock_refuses_a_pair_from_another_organization(self) -> None:
        game = Game.objects.create(
            league=self.fx.league,
            radiant_team=self.fx.teams[0],
            dire_team=self.other.teams[0],
        )
        response = self.client.post(
            f"/api/game/{game.pk}/lineup/lock/", {"expected_version": 0}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["code"], "team_not_in_league")
        self.assertFalse(GameLineupRevision.objects.exists())

    def test_game_without_tournament_or_league_refuses_team_changes(self) -> None:
        game = Game.objects.create(
            radiant_team=self.fx.teams[0], dire_team=self.fx.teams[1]
        )
        self.client.force_authenticate(self.fx.staff)
        response = self.correct(game, 0, dire_team_id=self.fx.teams[2].pk)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["code"], "lineup_scope_required")
        self.assertFalse(GameLineupRevision.objects.exists())


@override_settings(CACHEOPS_ENABLED=False)
class PinnedGameDisplayTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("gld")
        self.game = self.fx.game()
        self.client = APIClient()

    def test_bracket_shows_pinned_sides_and_live_ids(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        rename(
            self.fx.teams[0], "Renamed later", actor=self.fx.staff, via=TeamLogVia.WEB
        )
        game = Game.objects.get(pk=self.game.pk)
        game.winning_team = self.fx.teams[0]
        game.status = "completed"
        game.save()
        body = self.client.get(f"/api/bracket/tournaments/{self.fx.tournament.pk}/")
        self.assertEqual(body.status_code, 200, body.content)
        [match] = [m for m in body.json()["matches"] if m["pk"] == self.game.pk]
        self.assertEqual(match["radiant_team"]["name"], "Renamed later")
        self.assertEqual(match["lineup"]["radiant"]["name"], "gld team 0")
        self.assertEqual(match["lineup"]["winner_side"], "radiant")
        self.assertEqual(match["live_team_ids"]["winning"], self.fx.teams[0].pk)
        self.assertFalse(_keys(match["lineup"]) & PRIVATE_KEYS)

    def test_unpinned_game_has_no_display_sides(self) -> None:
        response = self.client.get(f"/api/games/{self.game.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        lineup = response.json()["lineup"]
        self.assertEqual(lineup["status"], LineupStatus.LIVE_PREVIEW)
        self.assertFalse(lineup["available"])
        self.assertIsNone(lineup["radiant"])

    def test_moved_tournament_hides_pinned_sides_from_public(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        other_org = type(self.fx.org).objects.create(name="gld other")
        other_league = type(self.fx.league).objects.create(
            name="gld other league", organization=other_org
        )
        self.fx.tournament.league = other_league
        self.fx.tournament.save(update_fields=["league"])
        lineup = self.client.get(f"/api/games/{self.game.pk}/").json()["lineup"]
        self.assertEqual(lineup["status"], LineupStatus.LOCKED)
        self.assertFalse(lineup["available"])
        self.assertIsNone(lineup["active_revision_id"])
        self.assertIsNone(lineup["radiant"])

    def test_game_and_tournament_lineups_omit_private_fields(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        correct_game_lineup(
            self.game.pk,
            expected_version=1,
            actor_id=self.fx.staff.pk,
            reason="Private correction note",
        )
        detail = self.client.get(f"/api/games/{self.game.pk}/").json()
        tournament = self.client.get(f"/api/tournaments/{self.fx.tournament.pk}/")
        self.client.force_authenticate(self.fx.staff)
        listing = self.client.get("/api/games/").json()
        self.client.force_authenticate(None)
        self.assertEqual(tournament.status_code, 200, tournament.content)
        lineups = [
            detail["lineup"],
            *(game["lineup"] for game in listing),
            *(game["lineup"] for game in tournament.json()["games"]),
        ]
        self.assertEqual(len(lineups), 3)
        for lineup in lineups:
            self.assertTrue(lineup["available"])
            self.assertEqual(lineup["version"], 2)
            self.assertFalse(_keys(lineup) & PRIVATE_KEYS)
            self.assertNotIn("Private correction note", str(lineup))


@override_settings(CACHEOPS_ENABLED=False)
class PinnedGameLoaderQueryTests(TestCase):
    """Pinned lineups load with their games, whatever the number of games."""

    def setUp(self) -> None:
        self.fx = LineupFixture("glq")
        self.client = APIClient()

    def add_games(self, count: int) -> None:
        for _ in range(count):
            game = self.fx.game()
            lock_game_lineup(game.pk, expected_version=0, actor_id=self.fx.staff.pk)
            Game.objects.filter(pk=game.pk).update(
                status="completed", winning_team=self.fx.teams[0]
            )

    def lineup_queries(self, path: str) -> int:
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.content)
        return sum(
            1
            for query in queries.captured_queries
            if any(f'FROM "{table}"' in query["sql"] for table in LINEUP_TABLES)
        )

    def total_queries(self, path: str) -> int:
        """Queries of a repeat read, after the first read's one-off row setup."""
        self.client.get(path)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.content)
        return len(queries)

    def test_tournament_detail_does_not_grow_with_pinned_games(self) -> None:
        path = f"/api/tournaments/{self.fx.tournament.pk}/"
        self.add_games(1)
        one = self.total_queries(path)
        self.add_games(4)
        self.assertEqual(self.total_queries(path), one)
        self.assertEqual(self.lineup_queries(path), 0)

    def test_tournament_list_does_not_grow_with_pinned_games(self) -> None:
        path = "/api/tournaments/"
        self.client.force_authenticate(self.fx.staff)
        self.add_games(1)
        one = self.total_queries(path)
        self.add_games(4)
        self.assertEqual(self.total_queries(path), one)

    def test_game_list_and_detail_join_pinned_lineups(self) -> None:
        self.add_games(5)
        self.client.force_authenticate(self.fx.staff)
        self.assertEqual(self.lineup_queries("/api/games/"), 0)
        self.client.force_authenticate(None)
        game = Game.objects.order_by("pk").first()
        self.assertEqual(self.lineup_queries(f"/api/games/{game.pk}/"), 0)

    def test_advance_winner_response_joins_pinned_lineup(self) -> None:
        game = self.fx.game()
        lock_game_lineup(game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        self.client.force_authenticate(self.fx.staff)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.post(
                f"/api/bracket/games/{game.pk}/advance-winner/",
                {"winner": "radiant"},
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["lineup"]["winner_side"], "radiant")
        lineup_selects = [
            q
            for q in queries.captured_queries
            if q["sql"].startswith("SELECT")
            and any(f'FROM "{table}"' in q["sql"] for table in LINEUP_TABLES)
        ]
        self.assertEqual(lineup_selects, [])
