from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import close_old_connections, connection
from django.test import TransactionTestCase
from rest_framework.test import APIClient

from app.models import CustomUser
from seasons.models import Season, SeasonLog
from seasons.tests.fixtures import make_org_league, make_season
from seasons.tests.test_permissions_matrix import transition_url


class SeasonConcurrencyTest(TransactionTestCase):
    def setUp(self) -> None:
        self.assertEqual(connection.vendor, "sqlite")
        self.assertFalse(connection.is_in_memory_db())
        _, league = make_org_league()
        self.season = make_season(league)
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
