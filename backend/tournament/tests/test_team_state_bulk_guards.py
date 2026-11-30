from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from tournament.models import Team, TeamLog, TeamState, Tournament
from tournament.services.team_state_recording import team_state_change

TRACKED_UPDATES: dict[str, object] = {
    "name": "Bulk renamed",
    "draft_order": 9,
    "current_points": 7,
    "placement": 3,
}


class TeamBulkGuardTests(TestCase):
    def setUp(self) -> None:
        self.tournament = Tournament.objects.create(
            name="Guarded", date_played=timezone.now()
        )
        self.other_tournament = Tournament.objects.create(
            name="Elsewhere", date_played=timezone.now()
        )
        self.captain = CustomUser.objects.create_user(username="guard_captain")
        self.deputy = CustomUser.objects.create_user(username="guard_deputy")
        self.team = Team.objects.create(
            name="Guarded team", tournament=self.tournament, captain=self.captain
        )
        self.team.members.add(self.captain, self.deputy)

    def persisted(self) -> Team:
        return Team.objects.nocache().get(pk=self.team.pk)

    def state_count(self) -> int:
        return TeamState.objects.filter(team_identity_id=self.team.pk).count()

    def assert_refused(self, call: object) -> None:
        before = (self.persisted().__dict__.copy(), self.state_count())
        logs = TeamLog.objects.count()
        with self.assertRaisesRegex(RuntimeError, "Tracked team"):
            call()  # type: ignore[operator]
        after = self.persisted().__dict__.copy()
        before[0].pop("_state")
        after.pop("_state")
        self.assertEqual(after, before[0])
        self.assertEqual(self.state_count(), before[1])
        self.assertEqual(TeamLog.objects.count(), logs)

    def test_tracked_queryset_update_refused_before_sql(self) -> None:
        for field, value in {
            **TRACKED_UPDATES,
            "captain": self.deputy,
            "deputy_captain": self.deputy,
            "tournament": self.other_tournament,
        }.items():
            with self.subTest(field=field):
                self.assert_refused(
                    lambda f=field, v=value: Team.objects.filter(
                        pk=self.team.pk
                    ).update(**{f: v})
                )

    def test_base_and_related_managers_refuse_tracked_update(self) -> None:
        self.assert_refused(
            lambda: Team._base_manager.filter(pk=self.team.pk).update(name="Base")
        )
        self.assert_refused(lambda: self.tournament.teams.update(name="Related"))
        self.assert_refused(
            lambda: self.captain.teams_as_captain.update(name="Reverse FK")
        )

    def test_mixed_runtime_and_tracked_update_refused(self) -> None:
        self.assert_refused(
            lambda: Team.objects.filter(pk=self.team.pk).update(
                draft_is_ready=True, name="Mixed"
            )
        )

    def test_runtime_draft_timing_update_permitted_without_state(self) -> None:
        states = self.state_count()
        updated = Team.objects.filter(tournament=self.tournament).update(
            draft_reserve_ms=1500,
            draft_is_ready=True,
            draft_is_connected=True,
            draft_has_connected=True,
        )
        self.assertEqual(updated, 1)
        team = self.persisted()
        self.assertEqual(team.draft_reserve_ms, 1500)
        self.assertTrue(team.draft_is_ready)
        self.assertEqual(self.state_count(), states)

    def test_tracked_update_of_no_rows_is_permitted(self) -> None:
        self.assertEqual(Team.objects.filter(pk=-1).update(name="Nobody"), 0)

    def test_update_inside_owner_covering_team_records_one_state(self) -> None:
        states = self.state_count()
        with team_state_change([self.team.pk]):
            Team.objects.filter(pk=self.team.pk).update(name="Owned", placement=2)
        latest = TeamState.objects.filter(team_identity_id=self.team.pk).latest(
            "revision"
        )
        self.assertEqual(self.state_count(), states + 1)
        self.assertEqual(latest.payload["name"], "Owned")
        self.assertEqual(latest.payload["placement"], 2)

    def test_update_inside_owner_not_covering_team_refused(self) -> None:
        other = Team.objects.create(name="Uncovered", tournament=self.tournament)

        def call() -> None:
            with team_state_change([other.pk]):
                Team.objects.filter(pk=self.team.pk).update(name="Escaped")

        self.assert_refused(call)

    def test_tracked_bulk_update_refused(self) -> None:
        team = self.persisted()
        team.name = "Bulk"

        self.assert_refused(lambda: Team.objects.bulk_update([team], ["name"]))

    def test_runtime_bulk_update_permitted(self) -> None:
        team = self.persisted()
        team.draft_reserve_ms = 900
        Team.objects.bulk_update([team], ["draft_reserve_ms"])
        self.assertEqual(self.persisted().draft_reserve_ms, 900)

    def test_bulk_update_inside_owner_records_state(self) -> None:
        team = self.persisted()
        team.current_points = 11
        with team_state_change([team.pk]):
            Team.objects.bulk_update([team], ["current_points"])
        latest = TeamState.objects.filter(team_identity_id=team.pk).latest("revision")
        self.assertEqual(latest.payload["points"], 11)

    def test_bulk_create_refused_without_owner(self) -> None:
        count = Team.objects.count()
        with self.assertRaisesRegex(RuntimeError, "Tracked team"):
            Team.objects.bulk_create(
                [Team(name="Bulk one", tournament=self.tournament)]
            )
        self.assertEqual(Team.objects.count(), count)

    def test_bulk_create_inside_owner_records_creation_states(self) -> None:
        with team_state_change([]):
            created = Team.objects.bulk_create(
                [
                    Team(name="Bulk one", tournament=self.tournament),
                    Team(name="Bulk two", tournament=self.tournament),
                ]
            )
        for team in created:
            state = TeamState.objects.get(team_identity_id=team.pk)
            self.assertEqual(state.origin, "creation")
            self.assertEqual(
                TeamLog.objects.get(after_state=state).action,
                "creation",
            )

    def test_direct_through_write_still_refused(self) -> None:
        through = Team.members.through
        with self.assertRaisesRegex(RuntimeError, "recorded related manager"):
            through.objects.filter(team_id=self.team.pk).delete()
        with self.assertRaisesRegex(RuntimeError, "recorded related manager"):
            through.objects.bulk_create(
                [through(team_id=self.team.pk, customuser_id=self.deputy.pk)]
            )
        self.assertEqual(
            set(self.team.members.nocache().values_list("pk", flat=True)),
            {self.captain.pk, self.deputy.pk},
        )
