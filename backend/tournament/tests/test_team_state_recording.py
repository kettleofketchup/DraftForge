from unittest.mock import patch

from django.db import transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from tests.legacy_team_data import legacy_rename, legacy_uncaptured_team
from tournament.models import Team, TeamLog, TeamState, Tournament
from tournament.models.team_log import TeamLogAction, TeamLogVia
from tournament.serializers.tournament import _is_pre_draft_team
from tournament.services import team_management
from tournament.services.team_audit import log_snapshot_fields, write_team_log
from tournament.services.team_state_recording import (
    ensure_current_team_state,
    team_state_change,
)


class RecorderActivationPreconditionTests(TestCase):
    def test_creation_bookkeeping_preserves_pre_draft_eligibility(self) -> None:
        captain = CustomUser.objects.create_user(username="recording_captain")
        team = Team.objects.create(name="Before draft", captain=captain)
        team.members.add(captain)
        self.assertTrue(_is_pre_draft_team(team))

        write_team_log(
            team,
            snapshot=log_snapshot_fields(team),
            action=TeamLogAction.CREATION,
            via=TeamLogVia.SYSTEM,
            details={},
        )

        self.assertTrue(_is_pre_draft_team(team))
        self.assertTrue(TeamLog.objects.filter(team=team).exists())

    def test_rollout_bookkeeping_preserves_pre_draft_eligibility(self) -> None:
        captain = CustomUser.objects.create_user(username="baseline_captain")
        team = Team.objects.create(name="Baseline before draft", captain=captain)
        team.members.add(captain)
        self.assertTrue(_is_pre_draft_team(team))

        write_team_log(
            team,
            snapshot=log_snapshot_fields(team),
            action=TeamLogAction.ROLLOUT_BASELINE,
            via=TeamLogVia.SYSTEM,
            details={},
        )

        self.assertTrue(_is_pre_draft_team(team))
        self.assertTrue(TeamLog.objects.filter(team=team).exists())

    def test_substantive_history_still_blocks_pre_draft_eligibility(self) -> None:
        captain = CustomUser.objects.create_user(username="renamed_captain")
        team = Team.objects.create(name="Renamed before draft", captain=captain)
        team.members.add(captain)
        write_team_log(
            team,
            snapshot=log_snapshot_fields(team),
            action=TeamLogAction.RENAME,
            via=TeamLogVia.WEB,
            details={},
        )

        self.assertFalse(_is_pre_draft_team(team))

    def test_state_change_history_still_blocks_pre_draft_eligibility(self) -> None:
        captain = CustomUser.objects.create_user(username="changed_captain")
        team = Team.objects.create(name="Changed", captain=captain)
        team.members.add(captain)
        write_team_log(
            team,
            snapshot=log_snapshot_fields(team),
            action=TeamLogAction.STATE_CHANGE,
            via=TeamLogVia.SYSTEM,
            details={},
        )
        self.assertFalse(_is_pre_draft_team(team))

    def test_rating_bookkeeping_preserves_pre_draft_eligibility(self) -> None:
        captain = CustomUser.objects.create_user(username="drifting_captain")
        team = Team.objects.create(name="Drifting", captain=captain)
        team.members.add(captain)
        payload = (
            TeamState.objects.filter(team_identity_id=team.pk)
            .latest("revision")
            .payload
        )
        drifted = {
            **payload,
            "draft_mmr_by_user_id": {str(captain.pk): 4200},
            "total_draft_mmr": 4200,
        }
        for action in (TeamLogAction.CAPTURE_REFRESH, TeamLogAction.STATE_CHANGE):
            write_team_log(
                team,
                snapshot=log_snapshot_fields(team),
                action=action,
                via=TeamLogVia.SYSTEM,
                details={"before": payload, "after": drifted},
            )

        self.assertTrue(_is_pre_draft_team(team))

        write_team_log(
            team,
            snapshot=log_snapshot_fields(team),
            action=TeamLogAction.STATE_CHANGE,
            via=TeamLogVia.SYSTEM,
            details={"before": payload, "after": {**drifted, "name": "Renamed"}},
        )
        self.assertFalse(_is_pre_draft_team(team))


class TeamStateRecordingTests(TestCase):
    def setUp(self) -> None:
        self.captain = CustomUser.objects.create_user(username="captain")
        self.member = CustomUser.objects.create_user(username="member")
        self.team = Team.objects.create(name="Original", captain=self.captain)
        self.team.members.add(self.captain)

    def states(self) -> list[TeamState]:
        return list(
            TeamState.objects.filter(team_identity_id=self.team.pk).order_by("revision")
        )

    def test_captain_only_add_after_creation_keeps_creation_semantics(self) -> None:
        states = self.states()
        self.assertEqual([s.origin for s in states], ["creation", "creation"])
        self.assertEqual(states[0].payload["member_ids"], [])
        self.assertEqual(states[-1].payload["member_ids"], [self.captain.pk])
        self.assertTrue(_is_pre_draft_team(self.team))
        self.assertEqual(
            set(
                TeamLog.objects.filter(team=self.team).values_list("action", flat=True)
            ),
            {TeamLogAction.CREATION},
        )

    def test_creation_context_with_captain_is_one_creation(self) -> None:
        with team_state_change([]) as change:
            team = Team.objects.create(name="Coalesced", captain=self.member)
            team.members.add(self.member)
        states = TeamState.objects.filter(team_identity_id=team.pk)
        self.assertEqual(states.count(), 1)
        self.assertEqual(states.get().payload["member_ids"], [self.member.pk])
        self.assertIn(team.pk, change.before)

    def test_captain_creation_route_records_one_creation_state(self) -> None:
        tournament = Tournament.objects.create(name="Route", date_played=timezone.now())
        staff = CustomUser.objects.create_superuser(
            username="route_staff", password="x"
        )
        client = APIClient()
        client.force_authenticate(staff)
        response = client.post(
            "/api/tournaments/create-team-from-captain",
            {"tournament_pk": tournament.pk, "user_pk": self.member.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        team = Team.objects.get(tournament=tournament, captain=self.member)
        state = TeamState.objects.get(team_identity_id=team.pk)
        self.assertEqual(state.origin, "creation")
        self.assertEqual(state.payload["member_ids"], [self.member.pk])
        self.assertTrue(_is_pre_draft_team(team))

    def test_inner_failure_caught_by_outer_leaves_no_inner_state(self) -> None:
        with team_state_change([self.team.pk]):
            with self.assertRaisesRegex(RuntimeError, "inner"):
                with transaction.atomic(), team_state_change([self.team.pk]):
                    self.team.members.add(self.member)
                    raise RuntimeError("inner")
            self.team.name = "Outer"
            self.team.save()
        latest = self.states()[-1]
        self.assertEqual(latest.payload["name"], "Outer")
        self.assertNotIn(self.member.pk, latest.payload["member_ids"])

    def test_successful_inner_in_rolled_back_savepoint_leaves_nothing(self) -> None:
        before = len(self.states())
        with team_state_change([self.team.pk]):
            with self.assertRaisesRegex(RuntimeError, "rollback"):
                with transaction.atomic():
                    with team_state_change([self.team.pk]):
                        self.team.members.add(self.member)
                    raise RuntimeError("rollback")
        self.assertEqual(len(self.states()), before)

    def test_non_captain_member_after_creation_is_state_change(self) -> None:
        self.team.members.add(self.member)
        self.assertEqual(self.states()[-1].origin, "mutation")
        self.assertFalse(_is_pre_draft_team(self.team))

    def test_creation_completion_does_not_hide_other_changes(self) -> None:
        self.team.name = "Renamed"
        self.team.save()
        self.assertEqual(self.states()[-1].origin, "mutation")
        self.assertFalse(_is_pre_draft_team(self.team))

    def test_redundant_add_records_nothing(self) -> None:
        before = len(self.states())
        self.team.members.add(self.captain)
        self.assertEqual(len(self.states()), before)

    def test_save_uses_persisted_update_fields_and_skips_noop(self) -> None:
        before = len(self.states())
        self.team.name = "Ignored"
        self.team.current_points = 4
        self.team.save(update_fields=["current_points"])
        self.team.save(update_fields=["current_points"])
        self.assertEqual(len(self.states()), before + 1)
        self.assertEqual(self.states()[-1].payload["name"], "Original")
        self.assertEqual(self.states()[-1].payload["points"], 4)

    def test_managed_rename_binds_existing_action_log(self) -> None:
        marker = set(TeamLog.objects.values_list("pk", flat=True))
        before = len(self.states())
        change = team_management.rename(
            self.team,
            "Renamed",
            actor=self.captain,
            reason="rename",
            via=TeamLogVia.WEB,
        )
        rows = list(TeamLog.objects.exclude(pk__in=marker))
        self.assertEqual([row.pk for row in rows], [change.log.pk])
        row = TeamLog.objects.get(pk=change.log.pk)
        self.assertEqual(row.before_state.payload["name"], "Original")
        self.assertEqual(row.after_state.payload["name"], "Renamed")
        self.assertEqual(len(self.states()), before + 1)

    def test_state_failure_rolls_back_scalar_and_audit(self) -> None:
        count = TeamLog.objects.count()
        before = len(self.states())
        with patch.object(TeamState, "save", side_effect=RuntimeError("state failed")):
            with self.assertRaisesRegex(RuntimeError, "state failed"):
                self.team.name = "Failed"
                self.team.save()
        self.team.refresh_from_db()
        self.assertEqual(self.team.name, "Original")
        self.assertEqual(len(self.states()), before)
        self.assertEqual(TeamLog.objects.count(), count)
        self.team.name = "Retry"
        self.team.save()
        self.assertEqual(len(self.states()), before + 1)

    def test_savepoint_rollback_then_mutation_has_no_ghost_state(self) -> None:
        with transaction.atomic():
            with self.assertRaisesRegex(RuntimeError, "rollback"):
                with transaction.atomic():
                    self.team.name = "Rolled back"
                    self.team.save()
                    raise RuntimeError("rollback")
            self.team.name = "Final"
            self.team.save()
        names = [s.payload["name"] for s in self.states()]
        self.assertNotIn("Rolled back", names)
        self.assertEqual(names[-2:], ["Original", "Final"])
        revisions = [s.revision for s in self.states()]
        self.assertEqual(revisions, list(range(1, len(revisions) + 1)))


class TeamStateCaptureTests(TestCase):
    def test_rollout_observation_has_baseline_log(self) -> None:
        team = legacy_uncaptured_team("Uncaptured")
        state = ensure_current_team_state(team)
        row = TeamLog.objects.get(team_snapshot_id=team.pk)
        self.assertEqual(state.origin, "rollout_baseline")
        self.assertEqual(row.action, "rollout_baseline")
        self.assertEqual(row.after_state_id, state.pk)
        self.assertIsNone(row.before_state_id)

    def test_capture_refresh_links_ledger_and_skips_noop(self) -> None:
        team = Team.objects.create(name="Captured")
        previous = TeamState.objects.get(team_identity_id=team.pk)
        legacy_rename(team, "External")
        state = ensure_current_team_state(team)
        row = TeamLog.objects.get(after_state_id=state.pk)
        self.assertEqual(row.action, "capture_refresh")
        self.assertEqual(row.before_state_id, previous.pk)
        self.assertEqual(state.payload["name"], "External")
        self.assertEqual(ensure_current_team_state(team).pk, state.pk)
        self.assertEqual(TeamState.objects.filter(team_identity_id=team.pk).count(), 2)

    def test_audit_failure_rolls_back_scalar_state_and_callbacks(self) -> None:
        team = Team.objects.create(name="Original")
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with patch.object(
                TeamLog, "save", side_effect=RuntimeError("audit failed")
            ):
                with self.assertRaisesRegex(RuntimeError, "audit failed"):
                    team.name = "Failed"
                    team.save()
        self.assertEqual(callbacks, [])
        team.refresh_from_db()
        self.assertEqual(team.name, "Original")
        self.assertEqual(TeamState.objects.filter(team_identity_id=team.pk).count(), 1)
        team.name = "Retry"
        team.save()
        self.assertEqual(TeamState.objects.filter(team_identity_id=team.pk).count(), 2)
