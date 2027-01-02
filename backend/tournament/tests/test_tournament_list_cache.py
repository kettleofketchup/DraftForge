"""Live-Redis cache behaviour of GET /api/tournaments-list/.

Must not run concurrently with a test stack that shares the same Redis.
"""

import pickle
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest import mock
from urllib.parse import urlsplit

from cacheops import invalidate_model
from cacheops.getset import cache_thing
from django.test import TransactionTestCase, override_settings
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.models import CustomUser
from events.constants import EventState
from events.models import Event
from league.models import League
from org.models import Organization, OrgUser
from tournament.models import Tournament
from user.tests.test_cacheops_integration import _redis_reachable

LIST_URL = "/api/tournaments-list/"
NOW = datetime(2026, 11, 13, 12, 0, tzinfo=UTC)


class TournamentListCacheTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._redis_ok = _redis_reachable()

    def setUp(self) -> None:
        if not self._redis_ok:
            self.skipTest("Cacheops Redis not reachable")
        prefix = mock.patch(
            "tournament.listing.TOURNAMENTS_LIST_CACHE_PREFIX",
            "test_tournaments_list_cache",
        )
        prefix.start()
        self.addCleanup(prefix.stop)
        for model in (Tournament, League, Organization, Event):
            invalidate_model(model)
        self.client = APIClient()

    def _get(self, qs: str, now: datetime = NOW, **extra: Any) -> Response:
        with mock.patch("tournament.buckets._now", return_value=now):
            return self.client.get(f"{LIST_URL}{qs}", **extra)

    def _stored_pages(self, spy: mock.MagicMock) -> list[dict[str, Any]]:
        return [
            c.args[2]
            for c in spy.call_args_list
            if isinstance(c.args[2], dict) and {"count", "results"} <= c.args[2].keys()
        ]

    def test_org_rename_invalidates(self) -> None:
        org = Organization.objects.create(
            name="Original", logo="https://cdn.example/old.png"
        )
        league = League.objects.create(organization=org, name="Cache League")
        tournament = Tournament.objects.create(
            name="Cache Cup", date_played=NOW + timedelta(days=2), league=league
        )

        def league_row() -> dict[str, Any]:
            response = self._get("?bucket=upcoming")
            self.assertEqual(response.status_code, 200)
            row = next(r for r in response.json() if r["pk"] == tournament.pk)
            return row["league"]

        self.assertEqual(league_row()["organization_name"], "Original")

        org.name = "Renamed"
        org.save()
        self.assertEqual(league_row()["organization_name"], "Renamed")

        org.logo = "https://cdn.example/new.png"
        org.save()
        self.assertEqual(
            league_row()["organization_logo"], "https://cdn.example/new.png"
        )

    @override_settings(ALLOWED_HOSTS=["a.example", "b.example", "testserver"])
    def test_cached_page_is_host_free(self) -> None:
        org = Organization.objects.create(name="Archive Org", logo="")
        league = League.objects.create(organization=org, name="Archive League")
        Tournament.objects.bulk_create(
            Tournament(
                name=f"Archive {i}",
                state="past",
                date_played=NOW - timedelta(days=10 + i),
                league=league,
            )
            for i in range(30)
        )

        with mock.patch("cacheops.query.cache_thing", wraps=cache_thing) as spy:
            first = self._get("?bucket=archived&page=1", HTTP_HOST="a.example")
        self.assertEqual(first.status_code, 200)
        stored = self._stored_pages(spy)
        self.assertEqual(len(stored), 1)
        raw = pickle.dumps(stored[0])
        self.assertNotIn(b"a.example", raw)
        self.assertNotIn(b"http", raw)

        with mock.patch("cacheops.query.cache_thing", wraps=cache_thing) as spy:
            second = self._get("?bucket=archived&page=1", HTTP_HOST="b.example")
        self.assertEqual(second.status_code, 200)
        self.assertEqual(self._stored_pages(spy), [])
        self.assertEqual(second.json()["count"], 30)
        self.assertIn("b.example", second.json()["next"])

    def _walk_archived(self, page_size: int) -> list[int]:
        pks: list[int] = []
        data = self._get(f"?bucket=archived&page=1&page_size={page_size}").json()
        pks += [r["pk"] for r in data["results"]]
        while data["next"] is not None:
            response = self._get(f"?{urlsplit(data['next']).query}")
            self.assertEqual(response.status_code, 200, response.content)
            data = response.json()
            pks += [r["pk"] for r in data["results"]]
        return pks

    def test_cached_cursor_pages_are_keyed_by_cursor(self) -> None:
        Tournament.objects.bulk_create(
            Tournament(
                name=f"Walk {i}", state="past", date_played=NOW - timedelta(days=10 + i)
            )
            for i in range(30)
        )
        expected = list(
            Tournament.objects.order_by("-date_played", "-pk").values_list(
                "pk", flat=True
            )
        )
        self.assertEqual(self._walk_archived(7), expected)
        with mock.patch("cacheops.query.cache_thing", wraps=cache_thing) as spy:
            self.assertEqual(self._walk_archived(7), expected)
        self.assertEqual(self._stored_pages(spy), [])
        self.assertEqual(self._walk_archived(4), expected)

    def test_cutoff_rollover(self) -> None:
        tournament = Tournament.objects.create(
            name="Rollover Cup", date_played=datetime(2026, 11, 11, tzinfo=UTC)
        )

        def pks(qs: str, now: datetime) -> set[int]:
            response = self._get(qs, now=now)
            self.assertEqual(response.status_code, 200)
            return {row["pk"] for row in response.json()}

        self.assertIn(tournament.pk, pks("?bucket=upcoming", NOW))
        next_day = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)
        self.assertNotIn(tournament.pk, pks("?bucket=upcoming", next_day))
        self.assertIn(tournament.pk, pks("?bucket=archived", next_day))

    def _open_signup_tournament(
        self,
        starts_in: timedelta = timedelta(hours=2),
        deadline_hours: int | None = None,
    ) -> Tournament:
        org = Organization.objects.create(name="Open Org", logo="")
        league = League.objects.create(organization=org, name="Open League")
        tournament = Tournament.objects.create(
            name="Open Cup", date_played=NOW + starts_in, league=league
        )
        Event.objects.create(
            organization=org,
            name="Open Event",
            scheduled_at=NOW + starts_in,
            state=EventState.SIGNUPS_OPEN,
            signup_deadline_hours=deadline_hours,
            tournament=tournament,
        )
        return tournament

    def _open_pks(self, now: datetime) -> set[int]:
        response = self._get("?bucket=upcoming&open_signups=1", now=now)
        self.assertEqual(response.status_code, 200)
        return {row["pk"] for row in response.json()}

    def test_passing_the_signup_deadline_drops_a_cached_listing(self) -> None:
        # The deadline closes sign-ups with no row change; the cache must follow.
        tournament = self._open_signup_tournament(
            starts_in=timedelta(hours=1, minutes=57), deadline_hours=1
        )
        expected = {56: {tournament.pk}, 58: set(), 60: set(), 90: set()}
        for minutes, pks in expected.items():
            with self.subTest(minutes=minutes):
                self.assertEqual(self._open_pks(NOW + timedelta(minutes=minutes)), pks)

    def test_event_state_change_invalidates(self) -> None:
        tournament = self._open_signup_tournament()
        self.assertEqual(self._open_pks(NOW), {tournament.pk})
        event = Event.objects.get(tournament=tournament)
        event.state = EventState.ROLL_CALL
        event.save()
        self.assertEqual(self._open_pks(NOW), set())

    def test_cached_cards_never_share_or_retain_event_grants(self) -> None:
        tournament = self._open_signup_tournament()
        event = Event.objects.get(tournament=tournament)
        helper = CustomUser.objects.create_user(username="helper")
        OrgUser.objects.create(organization=event.organization, user=helper)
        event.helpers.add(helper)

        def card() -> dict[str, Any]:
            return self._get("?bucket=upcoming").json()[0]

        self.client.force_authenticate(helper)
        self.assertEqual(card()["event_admin_user_id"], helper.pk)
        self.client.force_authenticate(None)
        self.assertNotIn("event_admin_user_id", card())
        self.client.force_authenticate(helper)
        self.assertEqual(card()["event_admin_user_id"], helper.pk)
        event.helpers.clear()
        self.assertNotIn("event_admin_user_id", card())
