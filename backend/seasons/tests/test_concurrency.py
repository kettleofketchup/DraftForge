from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import close_old_connections, connection
from django.test import TransactionTestCase
from rest_framework.test import APIClient

from app.models import CustomUser
from seasons.models import Season, SeasonLog, SeasonMatch, SeasonTeamMember
from seasons.tests.fixtures import (
    complete_round,
    make_closed_season,
    make_org_league,
    make_org_member,
    make_season,
    make_team,
    start_season,
)
from seasons.tests.test_permissions_matrix import members_url, transition_url


class SeasonConcurrencyTest(TransactionTestCase):
    def setUp(self) -> None:
        self.assertEqual(connection.vendor, "sqlite")
        self.assertFalse(connection.is_in_memory_db())
        self.org, self.league = make_org_league()
        self.season = make_season(self.league)
        self.admin = CustomUser.objects.create_user(
            username="race_admin", password="x", is_staff=True
        )

    def test_double_transition_one_wins(self) -> None:
        barrier = Barrier(2)

        def worker() -> tuple[int, str | None]:
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(self.admin)
                barrier.wait(timeout=20)
                response = client.post(
                    transition_url(self.season),
                    {"to": "registration_open"},
                    format="json",
                )
                return response.status_code, response.json().get("code")
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [
                f.result(timeout=60) for f in [pool.submit(worker) for _ in range(2)]
            ]
        self.assertEqual(sorted(r[0] for r in results), [200, 400])
        self.assertIn((400, "bad_transition"), results)
        self.assertEqual(
            Season.objects.get(pk=self.season.pk).status, "registration_open"
        )
        self.assertEqual(
            SeasonLog.objects.filter(
                season=self.season, action="season_transition"
            ).count(),
            1,
        )

    def test_concurrent_member_add_one_wins(self) -> None:
        Season.objects.filter(pk=self.season.pk).update(status="registration_open")
        teams = [
            make_team(self.season, make_org_member(self.org), status="pending")
            for _ in range(2)
        ]
        target = make_org_member(self.org)
        barrier = Barrier(2)

        def worker(index: int) -> tuple[int, str | None]:
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(self.admin)
                barrier.wait(timeout=20)
                response = client.post(
                    members_url(teams[index]), {"user_id": target.pk}, format="json"
                )
                return response.status_code, response.json().get("code")
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [
                f.result(timeout=60) for f in [pool.submit(worker, i) for i in range(2)]
            ]
        self.assertEqual(sorted(r[0] for r in results), [201, 400])
        self.assertIn((400, "already_on_team"), results)
        self.assertEqual(
            SeasonTeamMember.objects.filter(
                season=self.season, user=target, active=True
            ).count(),
            1,
        )

    def test_double_generate_one_wins(self) -> None:
        season, _ = make_closed_season(
            self.org, self.league, 4, format="swiss", swiss_rounds=3
        )
        start_season(season)
        complete_round(season, 1)
        url = f"/api/seasons/{season.pk}/schedule/generate/"
        barrier = Barrier(2)

        def worker() -> tuple[int, str | None]:
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(self.admin)
                barrier.wait(timeout=20)
                response = client.post(url, {"round": 2}, format="json")
                body = response.json()
                return response.status_code, (
                    body.get("code") if isinstance(body, dict) else None
                )
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [
                f.result(timeout=60) for f in [pool.submit(worker) for _ in range(2)]
            ]
        self.assertEqual(sorted(r[0] for r in results), [201, 400])
        self.assertIn((400, "already_generated"), results)
        self.assertEqual(SeasonMatch.objects.filter(season=season, round=2).count(), 2)
        self.assertEqual(
            SeasonLog.objects.filter(
                season=season, action="schedule_generated"
            ).count(),
            2,
        )
