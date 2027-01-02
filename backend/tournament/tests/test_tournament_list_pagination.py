from datetime import timedelta

from cacheops import invalidate_model
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from league.models import League
from org.models import Organization
from tournament.listing import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from tournament.models import Tournament
from tournament.tests.game_lineup_fixtures import LineupFixture
from user.tests.test_cacheops_integration import _redis_reachable

FULL_LISTS: tuple[str, ...] = ("/api/tournaments/", "/api/tournaments-basic/")
ENVELOPE_KEYS = {"count", "next", "previous", "results"}


class _TournamentListFixture:
    client: APIClient

    def setUp(self) -> None:
        self.client = APIClient()
        self.fx = LineupFixture("tlp")
        start = timezone.now()
        self.extra = [
            Tournament.objects.create(
                name=f"tlp extra {index}",
                league=self.fx.league,
                date_played=start - timedelta(days=index % 3),
            )
            for index in range(6)
        ]
        self.other_league = League.objects.create(
            name="tlp other league", organization=self.fx.org
        )
        self.other = Tournament.objects.create(
            name="tlp other", league=self.other_league, date_played=start
        )

    def pks(self, path: str, params: dict[str, object]) -> list[int]:
        response = self.client.get(path, params)
        self.assertEqual(response.status_code, 200, (path, params))
        return [row["pk"] for row in response.json()["results"]]


@override_settings(CACHEOPS_ENABLED=False)
class TournamentListPaginationTests(_TournamentListFixture, TestCase):
    def test_anonymous_gets_page_envelope(self) -> None:
        for path in FULL_LISTS:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            body = response.json()
            self.assertEqual(set(body), ENVELOPE_KEYS, path)
            self.assertEqual(body["count"], Tournament.objects.count(), path)
            self.assertIsNone(body["previous"], path)
            self.assertIsNone(body["next"], path)

    def test_format_suffix_is_public(self) -> None:
        response = self.client.get("/api/tournaments.json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), ENVELOPE_KEYS)

    def test_page_size_is_capped(self) -> None:
        Tournament.objects.bulk_create(
            Tournament(
                name=f"tlp bulk {index}",
                league=self.other_league,
                date_played=timezone.now(),
            )
            for index in range(MAX_PAGE_SIZE)
        )
        for path in FULL_LISTS:
            response = self.client.get(path, {"page_size": MAX_PAGE_SIZE + 50})
            self.assertEqual(response.status_code, 200, path)
            self.assertEqual(len(response.json()["results"]), MAX_PAGE_SIZE, path)
            self.assertIsNotNone(response.json()["next"], path)

    def test_default_page_size(self) -> None:
        Tournament.objects.bulk_create(
            Tournament(
                name=f"tlp bulk {index}",
                league=self.other_league,
                date_played=timezone.now(),
            )
            for index in range(DEFAULT_PAGE_SIZE)
        )
        for path in FULL_LISTS:
            for params in ({}, {"page_size": "abc"}, {"page_size": "0"}):
                response = self.client.get(path, params)
                self.assertEqual(
                    len(response.json()["results"]), DEFAULT_PAGE_SIZE, (path, params)
                )

    def test_pages_do_not_overlap(self) -> None:
        for path in FULL_LISTS:
            first = self.pks(path, {"page_size": 4})
            second = self.pks(path, {"page_size": 4, "page": 2})
            self.assertEqual(len(first), 4, path)
            self.assertFalse(set(first) & set(second), path)
            self.assertEqual(
                sorted(first + second),
                sorted(Tournament.objects.values_list("pk", flat=True)),
                path,
            )

    def test_next_and_previous_links(self) -> None:
        body = self.client.get("/api/tournaments/", {"page_size": 3}).json()
        self.assertIn("page=2", body["next"])
        self.assertIsNone(body["previous"])
        body = self.client.get("/api/tournaments/", {"page_size": 3, "page": 3}).json()
        self.assertIsNone(body["next"])
        self.assertIn("page=2", body["previous"])

    def test_order_is_newest_first_then_pk(self) -> None:
        rows = self.client.get("/api/tournaments/", {"page_size": 100}).json()[
            "results"
        ]
        expected = list(
            Tournament.objects.order_by("-date_played", "-pk").values_list(
                "pk", flat=True
            )
        )
        self.assertEqual([row["pk"] for row in rows], expected)

    def test_filters_combine_with_pagination(self) -> None:
        league_pks = {self.fx.tournament.pk, *(t.pk for t in self.extra)}
        first = self.pks(
            "/api/tournaments/", {"league": self.fx.league.pk, "page_size": 5}
        )
        second = self.pks(
            "/api/tournaments/",
            {"league": self.fx.league.pk, "page_size": 5, "page": 2},
        )
        self.assertEqual(set(first) | set(second), league_pks)
        self.assertEqual(len(first) + len(second), len(league_pks))
        response = self.client.get(
            "/api/tournaments/", {"league": self.fx.league.pk, "page_size": 5}
        )
        self.assertEqual(response.json()["count"], len(league_pks))
        self.assertEqual(
            self.pks("/api/tournaments/", {"league": self.other_league.pk}),
            [self.other.pk],
        )
        self.assertEqual(
            set(self.pks("/api/tournaments/", {"organization": self.fx.org.pk})),
            league_pks | {self.other.pk},
        )

    def test_organization_filter_matches_directly_owned(self) -> None:
        owner = Organization.objects.create(name="tlp owner")
        owned = Tournament.objects.create(
            name="tlp owned", organization=owner, date_played=timezone.now()
        )
        Tournament.objects.create(
            name="tlp owned in another league",
            organization=owner,
            league=self.other_league,
            date_played=timezone.now(),
        )
        self.assertEqual(
            self.pks("/api/tournaments/", {"organization": owner.pk}), [owned.pk]
        )

    def test_invalid_page_is_404(self) -> None:
        for path in FULL_LISTS:
            for page in ("99", "0", "-1", "abc", ""):
                response = self.client.get(path, {"page": page})
                self.assertEqual(response.status_code, 404, (path, page))

    def test_invalid_filter_is_400(self) -> None:
        for field in ("league", "organization"):
            response = self.client.get("/api/tournaments/", {field: "abc"})
            self.assertEqual(response.status_code, 400, field)
        self.assertEqual(
            self.client.get("/api/tournaments/", {"league": ""}).json()["count"],
            Tournament.objects.count(),
        )

    def test_detail_and_viewer_unchanged(self) -> None:
        pk = self.fx.tournament.pk
        detail = self.client.get(f"/api/tournaments/{pk}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["pk"], pk)
        self.assertIn("_users", detail.json())
        self.assertEqual(
            self.client.get(f"/api/tournaments/{pk}/viewer/").status_code, 200
        )
        basic = self.client.get(f"/api/tournaments-basic/{pk}/")
        self.assertEqual(basic.status_code, 200)
        self.assertEqual(basic.json()["pk"], pk)


class TournamentListCacheTests(_TournamentListFixture, TransactionTestCase):
    def setUp(self) -> None:
        self.assertTrue(_redis_reachable())
        super().setUp()
        for model in (Tournament, League):
            invalidate_model(model)
            self.addCleanup(invalidate_model, model)

    def tournament_queries(self, path: str, params: dict[str, object]) -> int:
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(path, params)
        self.assertEqual(response.status_code, 200, (path, params))
        return sum("app_tournament" in q["sql"] for q in queries)

    def test_junk_query_params_share_one_cache_entry(self) -> None:
        for path in FULL_LISTS:
            self.assertGreater(self.tournament_queries(path, {"junk": "1"}), 0, path)
            self.assertEqual(self.tournament_queries(path, {"junk": "2"}), 0, path)
            self.assertEqual(self.tournament_queries(path, {}), 0, path)
            self.assertEqual(
                self.tournament_queries(path, {"page": "1", "page_size": "24"}),
                0,
                path,
            )

    def test_cached_page_links_follow_the_request(self) -> None:
        self.client.get("/api/tournaments/", {"page_size": 2, "junk": "x"})
        body = self.client.get("/api/tournaments/", {"page_size": 2}).json()
        self.assertNotIn("junk", body["next"])

    def test_invalid_page_does_not_poison_cache(self) -> None:
        for path in FULL_LISTS:
            self.assertEqual(self.client.get(path, {"page": 99}).status_code, 404)
            self.assertEqual(self.client.get(path, {"page": 99}).status_code, 404)
            self.assertEqual(self.client.get(path, {"page": 1}).status_code, 200)
            self.assertEqual(self.client.get(path).status_code, 200)
