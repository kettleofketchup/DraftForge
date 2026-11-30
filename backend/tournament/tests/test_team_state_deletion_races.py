from collections.abc import Callable
from threading import Barrier, Thread

from django.db import connections
from django.test import TransactionTestCase

from app.models import CustomUser
from tournament.models import Team, TeamLog, TeamState
from tournament.services.team_state_recording import ensure_current_team_state


class TeamStateDeletionRaceTests(TransactionTestCase):
    def setUp(self) -> None:
        self.captain = CustomUser.objects.create_user(username="race_del_captain")
        self.players = [
            CustomUser.objects.create_user(username=f"race_del_{i}") for i in range(3)
        ]
        self.team = Team.objects.create(name="Deletion Race", captain=self.captain)
        self.team.members.add(self.captain, *self.players)

    def run_concurrently(self, *jobs: Callable[[], object]) -> None:
        barrier = Barrier(len(jobs))
        errors: list[BaseException] = []

        def wrap(job: Callable[[], object]) -> None:
            try:
                barrier.wait()
                job()
            except BaseException as exc:
                errors.append(exc)
            finally:
                connections.close_all()

        threads = [Thread(target=wrap, args=(job,)) for job in jobs]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])

    def states(self) -> list[TeamState]:
        return list(
            TeamState.objects.filter(team_identity_id=self.team.pk).order_by("revision")
        )

    def assert_linear_history(self) -> TeamState:
        states = self.states()
        self.assertEqual(
            [state.revision for state in states], list(range(1, len(states) + 1))
        )
        for state in states[1:]:
            self.assertEqual(
                TeamLog.objects.filter(
                    team_snapshot_id=self.team.pk, after_state=state
                ).count(),
                1,
            )
        return states[-1]

    def test_concurrent_user_deletions_both_recorded(self) -> None:
        first, second = self.players[0].pk, self.players[1].pk
        self.run_concurrently(
            lambda: CustomUser.objects.get(pk=first).delete(),
            lambda: CustomUser.objects.get(pk=second).delete(),
        )
        latest = self.assert_linear_history()
        self.assertEqual(
            latest.payload["member_ids"],
            sorted([self.captain.pk, self.players[2].pk]),
        )

    def test_concurrent_capture_and_captain_deletion(self) -> None:
        frozen = {state.pk: state.payload for state in self.states()}
        captain = self.captain.pk
        self.run_concurrently(
            lambda: ensure_current_team_state(
                Team.objects.nocache().get(pk=self.team.pk)
            ),
            lambda: CustomUser.objects.get(pk=captain).delete(),
        )
        latest = self.assert_linear_history()
        self.assertIsNone(latest.payload["captain_id"])
        self.assertNotIn(captain, latest.payload["member_ids"])
        for state in TeamState.objects.filter(pk__in=frozen):
            self.assertEqual(state.payload, frozen[state.pk])

    def test_concurrent_rename_and_member_deletion(self) -> None:
        player = self.players[0].pk

        def rename() -> None:
            team = Team.objects.nocache().get(pk=self.team.pk)
            team.name = "Renamed Race"
            team.save(update_fields=["name"])

        self.run_concurrently(
            rename, lambda: CustomUser.objects.get(pk=player).delete()
        )
        latest = self.assert_linear_history()
        self.assertEqual(latest.payload["name"], "Renamed Race")
        self.assertNotIn(player, latest.payload["member_ids"])
