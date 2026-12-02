"""Game pins, states, ledger rows and corrections commit or roll back together."""

import threading
from collections.abc import Callable
from unittest.mock import patch

from django.db import close_old_connections, transaction
from django.test import TransactionTestCase, override_settings

from org.models import OrgUserGameMmr
from tournament.models import Game, GameLineupRevision, TeamLog, TeamState
from tournament.models.team_log import TeamLogVia
from tournament.services.game_lifecycle import LineupError
from tournament.services.game_lineup import correct_game_lineup, lock_game_lineup
from tournament.services.team_management import rename
from tournament.tests.game_lineup_fixtures import LineupFixture


def _run_concurrently(*jobs: Callable[[], object]) -> list[object]:
    barrier = threading.Barrier(len(jobs))
    results: list[object] = [None] * len(jobs)

    def run(index: int) -> None:
        try:
            barrier.wait()
            results[index] = jobs[index]()
        except BaseException as exc:  # inspected by the caller
            results[index] = exc
        finally:
            close_old_connections()

    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(jobs))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


@override_settings(CACHEOPS_ENABLED=False)
class GameLineupAtomicityTests(TransactionTestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("glx")
        self.game = self.fx.game()

    def counts(self) -> tuple[int, int, int]:
        return (
            TeamState.objects.count(),
            TeamLog.objects.count(),
            GameLineupRevision.objects.count(),
        )

    def test_failed_pin_rolls_back_status_states_and_logs(self) -> None:
        OrgUserGameMmr.objects.filter(org_user__user=self.fx.members[0]).update(
            mmr=5000
        )
        before = self.counts()
        game = Game.objects.get(pk=self.game.pk)
        game.status = "live"
        with patch.object(
            GameLineupRevision, "clean", side_effect=RuntimeError("pin failed")
        ):
            with self.assertRaises(RuntimeError):
                game.save(update_fields=["status"])
        self.assertEqual(self.counts(), before)
        game = Game.objects.get(pk=self.game.pk)
        self.assertEqual(game.status, "pending")
        self.assertIsNone(game.active_lineup_id)

    def test_rolled_back_savepoint_leaves_no_half_pin(self) -> None:
        before = self.counts()
        with transaction.atomic():
            try:
                with transaction.atomic():
                    game = Game.objects.get(pk=self.game.pk)
                    game.status = "live"
                    game.save()
                    raise RuntimeError("later step failed")
            except RuntimeError:
                pass
            game = Game.objects.get(pk=self.game.pk)
            game.gameid = 99
            game.save()
        game = Game.objects.get(pk=self.game.pk)
        self.assertEqual((game.status, game.gameid), ("pending", 99))
        self.assertIsNone(game.active_lineup_id)
        self.assertEqual(game.lineup_version, 0)
        self.assertEqual(self.counts(), before)

    def test_simultaneous_corrections_allocate_one_version(self) -> None:
        def correct(reason: str) -> Callable[[], object]:
            return lambda: correct_game_lineup(
                self.game.pk,
                expected_version=0,
                actor_id=self.fx.staff.pk,
                reason=reason,
            )

        results = _run_concurrently(correct("First"), correct("Second"))
        revisions = [r for r in results if isinstance(r, GameLineupRevision)]
        errors = [r for r in results if isinstance(r, BaseException)]
        self.assertEqual(len(revisions), 1, results)
        self.assertEqual(len(errors), 1, results)
        self.assertIsInstance(errors[0], LineupError)
        self.assertEqual(errors[0].code, "stale_lineup_version")
        game = Game.objects.get(pk=self.game.pk)
        self.assertEqual(
            (game.lineup_version, game.active_lineup_id), (1, revisions[0].pk)
        )
        self.assertEqual(GameLineupRevision.objects.count(), 1)

    def test_simultaneous_locks_share_one_revision(self) -> None:
        def lock() -> GameLineupRevision:
            return lock_game_lineup(
                self.game.pk, expected_version=0, actor_id=self.fx.staff.pk
            )

        results = _run_concurrently(lock, lock)
        self.assertFalse([r for r in results if isinstance(r, BaseException)], results)
        self.assertEqual({r.pk for r in results}, {GameLineupRevision.objects.get().pk})

    def test_pin_racing_a_rename_freezes_a_complete_state(self) -> None:
        team = self.fx.teams[0]
        old_name = team.name
        results = _run_concurrently(
            lambda: lock_game_lineup(
                self.game.pk, expected_version=0, actor_id=self.fx.staff.pk
            ),
            lambda: rename(team, "Raced name", actor=self.fx.staff, via=TeamLogVia.WEB),
        )
        self.assertFalse([r for r in results if isinstance(r, BaseException)], results)
        revision = Game.objects.get(pk=self.game.pk).active_lineup
        pinned = revision.radiant_state
        self.assertIn(pinned.payload["name"], {old_name, "Raced name"})
        recorded = TeamState.objects.get(pk=pinned.pk)
        self.assertEqual(recorded.payload, pinned.payload)
