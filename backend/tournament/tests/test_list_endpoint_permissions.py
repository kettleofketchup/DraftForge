from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from tournament.tests.game_lineup_fixtures import LineupFixture


class _ListEndpointFixture(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.fx = LineupFixture("lep")
        self.game = self.fx.game()
        self.site_staff = CustomUser.objects.create_user(
            username="lep-site-staff", is_staff=True
        )
        self.member = self.fx.members[0]


@override_settings(CACHEOPS_ENABLED=False)
class ListEndpointPermissionTests(_ListEndpointFixture):
    def test_team_and_game_lists_deny_anonymous(self) -> None:
        for path in (
            "/api/teams/",
            "/api/games/",
            "/api/teams/?format=json",
            "/api/games/?x=1",
        ):
            self.assertEqual(self.client.get(path).status_code, 403, path)

    def test_team_and_game_lists_deny_non_staff(self) -> None:
        self.client.force_authenticate(self.member)
        for path in ("/api/teams/", "/api/games/"):
            self.assertEqual(self.client.get(path).status_code, 403, path)

    def test_team_and_game_lists_allow_site_staff(self) -> None:
        self.client.force_authenticate(self.site_staff)
        for path in ("/api/teams/", "/api/games/"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIsInstance(response.json(), list)
            self.assertTrue(response.json())

    def test_team_list_head_is_staff_only(self) -> None:
        self.client.force_authenticate(self.member)
        self.assertEqual(self.client.head("/api/teams/").status_code, 403)
        self.client.force_authenticate(self.site_staff)
        self.assertEqual(self.client.head("/api/teams/").status_code, 200)

    def test_team_retrieve_head_stays_open_to_members(self) -> None:
        self.client.force_authenticate(self.member)
        response = self.client.head(f"/api/teams/{self.fx.teams[0].pk}/")
        self.assertEqual(response.status_code, 200)

    def test_team_and_game_retrieve_stay_public(self) -> None:
        team = self.client.get(f"/api/teams/{self.fx.teams[0].pk}/")
        self.assertEqual(team.status_code, 200)
        game = self.client.get(f"/api/games/{self.game.pk}/")
        self.assertEqual(game.status_code, 200)

    def test_tournament_list_stays_public(self) -> None:
        response = self.client.get("/api/tournaments/")
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.json(), list)


class ListEndpointCacheTests(_ListEndpointFixture):
    def test_staff_primed_team_list_is_not_served_to_anonymous(self) -> None:
        self.client.force_authenticate(self.site_staff)
        self.assertEqual(self.client.get("/api/teams/").status_code, 200)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/teams/").status_code, 403)
