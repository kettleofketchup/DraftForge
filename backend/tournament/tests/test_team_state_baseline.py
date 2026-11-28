from collections.abc import Iterator
from contextlib import contextmanager
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from app.models import CustomUser
from tests.legacy_team_data import legacy_rename, legacy_uncaptured_team
from tournament.management.commands import baseline_team_states
from tournament.models import Team, TeamLog, TeamState
from tournament.services.team_state_recording import ensure_current_team_state


def _run(**options: object) -> str:
    out = StringIO()
    call_command("baseline_team_states", stdout=out, **options)
    return out.getvalue()


@override_settings(CACHEOPS_ENABLED=False)
class BaselineTeamStatesTests(TestCase):
    def setUp(self) -> None:
        self.legacy = [legacy_uncaptured_team(f"Legacy {index}") for index in range(3)]
        captain = CustomUser.objects.create_user(username="baseline-recorded")
        self.recorded = Team.objects.create(name="Recorded", captain=captain)
        self.recorded_states = list(
            TeamState.objects.filter(team_identity_id=self.recorded.pk).values_list(
                "pk", flat=True
            )
        )

    def _states(self, team: Team) -> list[TeamState]:
        return list(
            TeamState.objects.filter(team_identity_id=team.pk).order_by("revision")
        )

    def test_baselines_only_uncaptured_teams_at_observation_time(self) -> None:
        self.assertTrue(all(not self._states(team) for team in self.legacy))
        started = timezone.now()
        output = _run(batch_size=2)
        for team in self.legacy:
            states = self._states(team)
            self.assertEqual(len(states), 1)
            self.assertEqual(states[0].origin, "rollout_baseline")
            self.assertEqual(states[0].revision, 1)
            self.assertGreaterEqual(states[0].recorded_at, started)
            log = TeamLog.objects.get(team_snapshot_id=team.pk)
            self.assertEqual(log.action, "rollout_baseline")
            self.assertIsNone(log.before_state_id)
            self.assertEqual(log.after_state_id, states[0].pk)
        self.assertEqual(
            [state.pk for state in self._states(self.recorded)], self.recorded_states
        )
        self.assertIn("baselined=3", output)
        self.assertIn("already_recorded=1", output)
        self.assertIn("started_at=", output)
        self.assertIn("finished_at=", output)
        self.assertIn("No history before", output)
        self.assertNotIn("historical coverage", output.lower())

    def test_rerun_is_idempotent(self) -> None:
        _run(batch_size=2)
        states = TeamState.objects.count()
        logs = TeamLog.objects.count()
        output = _run(batch_size=2)
        self.assertEqual(TeamState.objects.count(), states)
        self.assertEqual(TeamLog.objects.count(), logs)
        self.assertIn("baselined=0", output)
        self.assertIn("already_recorded=4", output)

    def test_existing_capture_is_never_rebaselined_after_drift(self) -> None:
        legacy_rename(self.recorded, "Drifted")
        _run(batch_size=100)
        self.assertEqual(
            [state.pk for state in self._states(self.recorded)], self.recorded_states
        )
        self.assertFalse(
            TeamState.objects.filter(
                team_identity_id=self.recorded.pk, origin="rollout_baseline"
            ).exists()
        )

    def test_interrupted_run_resumes_without_duplicates(self) -> None:
        real = baseline_team_states.ensure_current_team_state
        calls = {"count": 0}

        def interrupt_second_call(team: Team, **kwargs: object) -> TeamState:
            calls["count"] += 1
            if calls["count"] == 2:
                raise RuntimeError("interrupted")
            return real(team, **kwargs)

        with (
            patch.object(
                baseline_team_states, "ensure_current_team_state", interrupt_second_call
            ),
            self.assertRaises(CommandError),
        ):
            _run(batch_size=1)
        first = self._states(self.legacy[0])
        self.assertEqual(len(first), 1)
        self.assertFalse(self._states(self.legacy[1]))
        output = _run(batch_size=1)
        self.assertIn("baselined=2", output)
        self.assertEqual(
            [state.pk for state in self._states(self.legacy[0])], [first[0].pk]
        )
        for team in self.legacy:
            self.assertEqual(len(self._states(team)), 1)

    def test_state_recorded_by_a_concurrent_writer_is_not_counted(self) -> None:
        real_atomic = transaction.atomic
        writer = {"done": False}

        @contextmanager
        def writer_first(*args: object, **kwargs: object) -> Iterator[None]:
            if not writer["done"]:
                writer["done"] = True
                ensure_current_team_state(self.legacy[0])
            with real_atomic(*args, **kwargs):
                yield

        with patch.object(
            baseline_team_states, "transaction", SimpleNamespace(atomic=writer_first)
        ):
            output = _run(batch_size=10)
        self.assertIn("baselined=2", output)
        self.assertIn("already_recorded=2", output)
        self.assertEqual(len(self._states(self.legacy[0])), 1)

    def test_rejects_non_positive_batch_size(self) -> None:
        with self.assertRaises(CommandError):
            _run(batch_size=0)
