from threading import Barrier, Thread
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, close_old_connections
from django.db.models import QuerySet
from django.test import TransactionTestCase, override_settings
from django.urls import include, path
from django.utils import timezone
from rest_framework.test import APIClient

from backend import urls as backend_urls
from draft.models import DraftTeam, HeroDraft
from tests.test_herodraft import get_or_create_test_draft
from tournament.models import Game, Team, Tournament

User = get_user_model()
URL = "/api/tests/herodraft-by-key/two_captain_test/"
WORKERS = 8
urlpatterns = [
    path("api/tests/", include("tests.urls")),
    *backend_urls.urlpatterns,
]


def _winners_final() -> Game:
    tournament = Tournament.objects.create(
        name="Real Tournament 38", date_played=timezone.now()
    )
    teams = [
        Team.objects.create(
            tournament=tournament,
            name=f"race-{side}",
            captain=User.objects.create_user(username=f"race-cap-{side}"),
        )
        for side in ("radiant", "dire")
    ]
    return Game.objects.create(
        tournament=tournament,
        radiant_team=teams[0],
        dire_team=teams[1],
        round=2,
        position=0,
        bracket_type="winners",
    )


@override_settings(
    TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test", ROOT_URLCONF=__name__
)
class HeroDraftByKeyRaceTests(TransactionTestCase):
    def setUp(self) -> None:
        self.game = _winners_final()

    def test_concurrent_first_calls_share_one_draft(self) -> None:
        barrier = Barrier(WORKERS)
        results: list[tuple[int, int | None]] = []

        def call() -> None:
            try:
                barrier.wait()
                response = APIClient().get(URL)
                results.append((response.status_code, response.data.get("pk")))
            finally:
                close_old_connections()

        threads = [Thread(target=call) for _ in range(WORKERS)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)

        self.assertEqual(len(results), WORKERS)
        self.assertEqual({status for status, _ in results}, {200}, results)
        draft = HeroDraft.objects.nocache().get(game=self.game)
        self.assertEqual({pk for _, pk in results}, {draft.pk})
        self.assertEqual(DraftTeam.objects.nocache().filter(draft=draft).count(), 2)

    def test_losing_create_returns_the_winners_draft(self) -> None:
        winner = HeroDraft.objects.create(game=self.game, state="waiting_for_captains")
        with patch.object(
            QuerySet, "get_or_create", side_effect=IntegrityError("UNIQUE")
        ):
            draft = get_or_create_test_draft(self.game, "waiting_for_captains")
        self.assertEqual(draft.pk, winner.pk)
