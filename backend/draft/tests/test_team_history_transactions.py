"""Pick, state, ledger and checkpoint writes commit or roll back together."""

import threading
from unittest.mock import patch

from django.db import close_old_connections
from django.test import TransactionTestCase, override_settings

from draft.models import Draft, DraftCheckpoint, DraftEvent, DraftRound
from draft.tests.team_fixtures import TimedDraftFixture
from tournament.models import Team, TeamLog, TeamState


@override_settings(CACHEOPS_ENABLED=False)
class PickAtomicityTests(TransactionTestCase):
    def setUp(self) -> None:
        self.fx = TimedDraftFixture(prefix="hx", timer_enabled=False)

    def counts(self) -> tuple[int, int, int, int]:
        return (
            TeamState.objects.count(),
            TeamLog.objects.count(),
            DraftCheckpoint.objects.count(),
            DraftEvent.objects.filter(event_type="player_picked").count(),
        )

    def test_injected_checkpoint_failure_rolls_back_the_whole_pick(self) -> None:
        before = self.counts()
        rnd = self.fx.round(1)
        player = self.fx.players[0]
        with patch.object(
            DraftCheckpoint,
            "clean",
            side_effect=RuntimeError("checkpoint storage failed"),
        ):
            response = self.fx.pick(rnd, self.fx.staff, player)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.counts(), before)
        self.assertIsNone(DraftRound.objects.get(pk=rnd.pk).choice_id)
        self.assertFalse(
            Team.objects.get(pk=self.fx.teams[0].pk)
            .members.filter(pk=player.pk)
            .exists()
        )

    def test_pool_capture_failure_rolls_back_pick(self) -> None:
        before = self.counts()
        rnd = self.fx.round(1)
        player = self.fx.players[0]
        with patch(
            "draft.services.team_history.capture_available_pool",
            side_effect=RuntimeError("pool capture failed"),
        ):
            response = self.fx.pick(rnd, self.fx.staff, player)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.counts(), before)
        self.assertIsNone(DraftRound.objects.get(pk=rnd.pk).choice_id)
        self.assertFalse(
            Team.objects.get(pk=self.fx.teams[0].pk)
            .members.filter(pk=player.pk)
            .exists()
        )

    def test_concurrent_picks_allocate_distinct_sequences(self) -> None:
        rounds = [self.fx.round(1), self.fx.round(2)]
        players = self.fx.players[:2]
        barrier = threading.Barrier(2)
        statuses: list[int] = []
        errors: list[BaseException] = []

        def pick(index: int) -> None:
            try:
                barrier.wait()
                response = self.fx.pick(rounds[index], self.fx.staff, players[index])
                statuses.append(response.status_code)
            except BaseException as exc:  # surfaced by the assertion below
                errors.append(exc)
            finally:
                close_old_connections()

        threads = [threading.Thread(target=pick, args=(i,)) for i in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(errors, [])
        self.assertEqual(sorted(statuses), [201, 201])
        draft = Draft.objects.get(pk=self.fx.draft.pk)
        recorded = list(
            DraftCheckpoint.objects.filter(run_id=draft.active_run_id).order_by(
                "sequence"
            )
        )
        self.assertEqual([c.sequence for c in recorded], [1, 2, 3])
        self.assertEqual(draft.history_sequence, 3)
        last = recorded[-1]
        chosen = {r["choice_id"] for r in last.context["rounds"]} - {None}
        self.assertEqual(chosen, {p.pk for p in players})
        middle = recorded[1]
        self.assertEqual(
            len({r["choice_id"] for r in middle.context["rounds"]} - {None}), 1
        )
        for checkpoint in recorded[1:]:
            team_id = checkpoint.drafting_team_id
            state = TeamState.objects.get(pk=checkpoint.team_state_ids()[team_id])
            self.assertIn(checkpoint.choice_id, state.payload["member_ids"])
