from datetime import date
from typing import Any

from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from app.models import CustomUser
from league.models import League
from seasons.models import LeagueSeasonSettings
from seasons.tests.fixtures import make_org_league
from tests.cache import flush_run_cache
from tournament.models import Tournament
from user.tests.test_cacheops_integration import _redis_reachable


def _detail(league: League) -> str:
    return f"/api/leagues/{league.pk}/"


class LeaguePayloadTest(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.org, self.league = make_org_league(enabled=True)
        _, self.off_league = make_org_league(enabled=False)

    def test_retrieve_has_seasons_enabled_field(self) -> None:
        self.assertIs(
            self.client.get(_detail(self.league)).json()["seasons_enabled"], True
        )
        self.assertIs(
            self.client.get(_detail(self.off_league)).json()["seasons_enabled"], False
        )
        LeagueSeasonSettings.objects.filter(league=self.off_league).delete()
        self.assertIs(
            self.client.get(_detail(self.off_league)).json()["seasons_enabled"], False
        )

    def test_list_payload_has_no_seasons_enabled(self) -> None:
        response = self.client.get("/api/leagues/")
        self.assertEqual(response.status_code, 200)
        items = response.json()
        items = items["results"] if isinstance(items, dict) else items
        self.assertTrue(items)
        for item in items:
            self.assertNotIn("seasons_enabled", item)

    def test_tournament_payload_league_has_no_seasons_enabled(self) -> None:
        tournament = Tournament.objects.create(
            name="Seasons Payload Cup", date_played=date.today(), league=self.league
        )
        response = self.client.get(f"/api/tournaments/{tournament.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        league = response.json()["league"]
        self.assertEqual(league["pk"], self.league.pk)
        self.assertNotIn("seasons_enabled", league)

    def test_list_sql_has_no_seasons_table(self) -> None:
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get("/api/leagues/")
        self.assertEqual(response.status_code, 200)
        for query in ctx.captured_queries:
            self.assertNotIn("seasons_", query["sql"])

    def test_retrieve_adds_no_query(self) -> None:
        def count(league: League) -> int:
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(_detail(league)).status_code, 200)
            return len(ctx.captured_queries)

        with_row = count(self.league)
        LeagueSeasonSettings.objects.filter(league=self.league).delete()
        without_row = count(self.league)
        self.assertEqual(with_row, without_row)
        with self.assertNumQueries(without_row):
            self.client.get(_detail(self.league))

    def test_update_response_has_seasons_enabled(self) -> None:
        admin = CustomUser.objects.create_user(
            username="season_payload_admin", password="x", is_staff=True
        )
        self.client.force_authenticate(admin)
        response = self.client.patch(
            _detail(self.league), {"description": "x"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIs(response.json()["seasons_enabled"], True)


@override_settings(CACHEOPS_ENABLED=True)
class SeasonsToggleInvalidatesRetrieveTest(TransactionTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._redis_ok = _redis_reachable()

    def setUp(self) -> None:
        if not self._redis_ok:
            self.fail("Cacheops Redis not reachable: cache tests cannot run")
        flush_run_cache()
        self.org, self.league = make_org_league(enabled=False)
        self.admin = CustomUser.objects.create_user(
            username="season_cache_admin", password="x", is_staff=True
        )
        self.client = APIClient()

    def _flag(self) -> Any:
        response = self.client.get(_detail(self.league))
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["seasons_enabled"]

    def test_toggle_flips_cached_retrieve(self) -> None:
        self.assertIs(self._flag(), False)
        self.assertIs(self._flag(), False)
        admin_client = APIClient()
        admin_client.force_authenticate(self.admin)
        response = admin_client.put(
            f"/api/leagues/{self.league.pk}/seasons/settings/",
            {"enabled": True},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIs(self._flag(), True)
        response = admin_client.put(
            f"/api/leagues/{self.league.pk}/seasons/settings/",
            {"enabled": False},
            format="json",
        )
        self.assertIs(self._flag(), False)
