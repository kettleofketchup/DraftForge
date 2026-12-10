from threading import Barrier, Thread

from django.db import connections
from django.test import TransactionTestCase

from app.models import CustomUser
from tournament.models import Team, TeamLog, TeamState
from tournament.services.team_state_recording import ensure_current_team_state


class TeamStateConcurrencyTests(TransactionTestCase):
    def test_independent_connections_allocate_unique_revisions(self) -> None:
        captain = CustomUser.objects.create_user(username="race_captain")
        players = [
            CustomUser.objects.create_user(username=f"race_{i}") for i in range(4)
        ]
        team = Team.objects.create(name="Race", captain=captain)
        team.members.add(captain, *players)
        barrier = Barrier(2)
        errors: list[BaseException] = []

        def rename(label: str) -> None:
            try:
                barrier.wait()
                fresh = Team.objects.nocache().get(pk=team.pk)
                fresh.name = label
                fresh.save(update_fields=["name"])
            except BaseException as exc:
                errors.append(exc)
            finally:
                connections.close_all()

        def remove() -> None:
            try:
                barrier.wait()
                Team.objects.nocache().get(pk=team.pk).members.remove(players[0])
            except BaseException as exc:
                errors.append(exc)
            finally:
                connections.close_all()

        threads = [Thread(target=rename, args=("Renamed",)), Thread(target=remove)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(errors, [])
        revisions = list(
            TeamState.objects.filter(team_identity_id=team.pk)
            .order_by("revision")
            .values_list("revision", flat=True)
        )
        self.assertEqual(revisions, list(range(1, len(revisions) + 1)))
        latest = (
            TeamState.objects.filter(team_identity_id=team.pk)
            .latest("revision")
            .payload
        )
        self.assertEqual(latest["name"], "Renamed")
        self.assertNotIn(players[0].pk, latest["member_ids"])

    def test_capture_races_rename_without_duplicate_or_lost_revision(self) -> None:
        team = Team.objects.create(name="Capture Race")
        barrier = Barrier(2)
        errors: list[BaseException] = []

        def capture() -> None:
            try:
                barrier.wait()
                ensure_current_team_state(Team.objects.nocache().get(pk=team.pk))
            except BaseException as exc:
                errors.append(exc)
            finally:
                connections.close_all()

        def rename() -> None:
            try:
                barrier.wait()
                fresh = Team.objects.nocache().get(pk=team.pk)
                fresh.name = "Captured Rename"
                fresh.save(update_fields=["name"])
            except BaseException as exc:
                errors.append(exc)
            finally:
                connections.close_all()

        threads = [Thread(target=capture), Thread(target=rename)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(errors, [])
        states = list(
            TeamState.objects.filter(team_identity_id=team.pk).order_by("revision")
        )
        self.assertEqual([state.revision for state in states], [1, 2])
        self.assertEqual(states[-1].payload["name"], "Captured Rename")
        self.assertEqual(
            TeamLog.objects.filter(
                team_snapshot_id=team.pk, after_state=states[-1]
            ).count(),
            1,
        )
