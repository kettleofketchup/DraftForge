from django.test import TestCase, override_settings
from rest_framework.response import Response
from rest_framework.test import APIClient

from tournament.models import Game
from tournament.services.game_lineup import lock_game_lineup
from tournament.tests.game_lineup_fixtures import LineupFixture


def _fresh(game_id: int) -> Game:
    return Game.objects.nocache().get(pk=game_id)


@override_settings(CACHEOPS_ENABLED=False)
class GameSerializerTeamIdWriteTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("gst")
        self.client = APIClient()
        self.client.force_authenticate(self.fx.staff)

    def patch(self, game: Game, **body: object) -> Response:
        return self.client.patch(f"/api/games/{game.pk}/", body, format="json")

    def test_create_stores_each_side(self) -> None:
        response = self.client.post(
            "/api/games/",
            {
                "tournament_id": self.fx.tournament.pk,
                "radiant_team_id": self.fx.teams[0].pk,
                "dire_team_id": self.fx.teams[1].pk,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(body["radiant_team"]["pk"], self.fx.teams[0].pk)
        self.assertEqual(body["dire_team"]["pk"], self.fx.teams[1].pk)
        game = _fresh(body["pk"])
        self.assertEqual(game.radiant_team_id, self.fx.teams[0].pk)
        self.assertEqual(game.dire_team_id, self.fx.teams[1].pk)

    def test_patch_both_sides_stores_each_side(self) -> None:
        game = self.fx.game(radiant_team=None, dire_team=None)
        response = self.patch(
            game,
            radiant_team_id=self.fx.teams[2].pk,
            dire_team_id=self.fx.teams[0].pk,
        )
        self.assertEqual(response.status_code, 200, response.content)
        game = _fresh(game.pk)
        self.assertEqual(game.radiant_team_id, self.fx.teams[2].pk)
        self.assertEqual(game.dire_team_id, self.fx.teams[0].pk)

    def test_patch_radiant_only_leaves_dire(self) -> None:
        game = self.fx.game()
        response = self.patch(game, radiant_team_id=self.fx.teams[2].pk)
        self.assertEqual(response.status_code, 200, response.content)
        game = _fresh(game.pk)
        self.assertEqual(game.radiant_team_id, self.fx.teams[2].pk)
        self.assertEqual(game.dire_team_id, self.fx.teams[1].pk)

    def test_patch_dire_only_leaves_radiant(self) -> None:
        game = self.fx.game()
        response = self.patch(game, dire_team_id=self.fx.teams[2].pk)
        self.assertEqual(response.status_code, 200, response.content)
        game = _fresh(game.pk)
        self.assertEqual(game.radiant_team_id, self.fx.teams[0].pk)
        self.assertEqual(game.dire_team_id, self.fx.teams[2].pk)

    def test_pinned_lineup_rejects_side_change(self) -> None:
        game = self.fx.game()
        lock_game_lineup(game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        for field in ("radiant_team_id", "dire_team_id"):
            with self.subTest(field=field):
                response = self.patch(game, **{field: self.fx.teams[2].pk})
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(response.json()["code"], "lineup_correction_required")
                game = _fresh(game.pk)
                self.assertEqual(game.radiant_team_id, self.fx.teams[0].pk)
                self.assertEqual(game.dire_team_id, self.fx.teams[1].pk)
