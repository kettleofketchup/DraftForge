"""Semantic draft boundaries append all-team checkpoints to immutable runs."""

from datetime import timedelta

from django.db import transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.models import (
    Draft,
    DraftCheckpoint,
    DraftEvent,
    DraftHistoryRun,
    DraftRound,
)
from draft.services.team_history import draft_action
from draft.services.team_timeout import skip_turn
from draft.tests.team_fixtures import TimedDraftFixture
from org.models import GameType
from tests.legacy_team_data import legacy_round_choice
from tests.populate.utils import ensure_org_user
from tournament.models import Team, TeamLog, TeamState

MMRS: list[int] = [1000, 2000, 3000, 4000]


def checkpoints(draft: Draft) -> list[DraftCheckpoint]:
    run_id = Draft.objects.nocache().get(pk=draft.pk).active_run_id
    return list(DraftCheckpoint.objects.filter(run_id=run_id).order_by("sequence"))


def payload(checkpoint: DraftCheckpoint, team: Team) -> dict:
    state_id = checkpoint.team_state_ids()[team.pk]
    return TeamState.objects.get(pk=state_id).payload


class HistoryFixtureMixin:
    def make(self, **kwargs: object) -> TimedDraftFixture:
        options = {"timer_enabled": False, "prefix": "ht", **kwargs}
        self.fx = TimedDraftFixture(**options)
        return self.fx

    def pick(self, pick_number: int, player: CustomUser | None = None) -> DraftRound:
        rnd = self.fx.round(pick_number)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.fx.pick(rnd, self.fx.staff, player)
        self.assertEqual(response.status_code, 201, response.data)
        return self.fx.round(pick_number)


class InitializationTests(HistoryFixtureMixin, TestCase):
    def test_untimed_initialization_maps_every_team(self) -> None:
        fx = self.make()
        draft = Draft.objects.nocache().get(pk=fx.draft.pk)
        [initial] = checkpoints(draft)
        self.assertEqual(initial.kind, "initialized")
        self.assertIsNone(initial.round_id)
        self.assertEqual(set(initial.team_state_ids()), {team.pk for team in fx.teams})
        self.assertEqual(len(initial.context["rounds"]), 16)
        self.assertTrue(all(r["choice_id"] is None for r in initial.context["rounds"]))
        run = DraftHistoryRun.objects.get(pk=draft.active_run_id)
        self.assertEqual(run.draft_style, "snake")

    def test_ineligible_team_is_still_captured(self) -> None:
        fx = self.make()
        outsider = Team.objects.create(tournament=fx.tournament, name="Outsider")
        fx.draft.build_rounds()
        [initial] = checkpoints(fx.draft)
        self.assertIn(outsider.pk, initial.team_state_ids())

    def test_shuffle_setup_bulk_creation_records_no_pick_history(self) -> None:
        fx = self.make(style="shuffle", captain_mmrs=MMRS)
        [initial] = checkpoints(fx.draft)
        rounds = initial.context["rounds"]
        self.assertEqual(rounds[0]["captain_id"], fx.captains[0].pk)
        self.assertTrue(all(r["captain_id"] is None for r in rounds[1:]))
        self.assertFalse(
            DraftRound.objects.filter(
                draft=fx.draft, committed_checkpoint__isnull=False
            ).exists()
        )


class PickCheckpointTests(HistoryFixtureMixin, TestCase):
    def test_pick_captures_every_team_and_reuses_unchanged_states(self) -> None:
        fx = self.make(captain_mmrs=MMRS)
        org = fx.tournament.league.organization
        player = fx.players[0]
        ensure_org_user(player, org, mmr=2500)
        rnd = self.pick(1, player)

        initial, picked = checkpoints(fx.draft)
        self.assertEqual(picked.kind, "pick_committed")
        self.assertEqual(picked.sequence, 2)
        self.assertEqual(
            (picked.round_id, picked.picker_id, picked.choice_id),
            (rnd.pk, fx.captains[0].pk, player.pk),
        )
        self.assertEqual(picked.drafting_team_id, fx.teams[0].pk)
        self.assertEqual(rnd.committed_checkpoint_id, picked.pk)
        self.assertEqual(picked.context["previous_checkpoint_id"], str(initial.pk))
        picked_team = payload(picked, fx.teams[0])
        self.assertIn(player.pk, picked_team["member_ids"])
        self.assertEqual(picked_team["total_draft_mmr"], 1000 + 2500)
        for team in fx.teams[1:]:
            self.assertEqual(
                picked.team_state_ids()[team.pk], initial.team_state_ids()[team.pk]
            )
        self.assertEqual(picked.context["rounds"][0]["choice_id"], player.pk)
        self.assertEqual(
            initial.context["rounds"][0]["choice_id"], None, "earlier facts kept"
        )

    def test_no_organization_ratings_total_zero(self) -> None:
        fx = self.make()
        self.pick(1)
        picked = checkpoints(fx.draft)[-1]
        team = payload(picked, fx.teams[0])
        self.assertEqual(team["total_draft_mmr"], 0)
        self.assertIsNone(team["rating_context"]["organization_id"])

    def test_deadlock_ratings_are_game_specific(self) -> None:
        fx = self.make(captain_mmrs=MMRS)
        fx.tournament.game_type = GameType.DEADLOCK
        fx.tournament.save()
        org = fx.tournament.league.organization
        player = fx.players[0]
        ensure_org_user(
            player, org, game_mmrs={GameType.DOTA2: 9000, GameType.DEADLOCK: 1200}
        )
        self.pick(1, player)
        team = payload(checkpoints(fx.draft)[-1], fx.teams[0])
        self.assertEqual(team["rating_context"]["game_type"], GameType.DEADLOCK)
        self.assertEqual(team["draft_mmr_by_user_id"][str(player.pk)], 1200)

    def test_external_rating_change_is_frozen_at_the_next_boundary(self) -> None:
        fx = self.make(captain_mmrs=MMRS)
        org = fx.tournament.league.organization
        self.pick(1)
        before = checkpoints(fx.draft)[-1]
        ensure_org_user(fx.captains[3], org, mmr=4500)
        self.pick(2)
        after = checkpoints(fx.draft)[-1]
        old_id = before.team_state_ids()[fx.teams[3].pk]
        new_id = after.team_state_ids()[fx.teams[3].pk]
        self.assertNotEqual(old_id, new_id)
        self.assertEqual(TeamState.objects.get(pk=new_id).origin, "capture_refresh")
        self.assertEqual(payload(before, fx.teams[3])["total_draft_mmr"], 4000)
        self.assertEqual(payload(after, fx.teams[3])["total_draft_mmr"], 4500)
        self.assertTrue(
            TeamLog.objects.filter(
                action="capture_refresh", after_state_id=new_id
            ).exists()
        )

    def test_shuffle_checkpoint_follows_next_assignment_and_tie(self) -> None:
        fx = self.make(style="shuffle", captain_mmrs=[1000, 2000, 2000, 3000])
        player = fx.players[0]
        ensure_org_user(player, fx.tournament.league.organization, mmr=2500)
        rnd = self.pick(1, player)
        picked = checkpoints(fx.draft)[-1]
        self.assertEqual(picked.round_id, rnd.pk)
        self.assertEqual(picked.drafting_team_id, fx.teams[0].pk)
        nxt = picked.context["rounds"][1]
        self.assertIn(nxt["team_id"], {fx.teams[1].pk, fx.teams[2].pk})
        self.assertTrue(nxt["was_tie"])
        self.assertEqual(nxt["tie_roll_data"]["pick_number"], 2)

    def test_direct_model_pick_delegates_to_the_pick_action(self) -> None:
        fx = self.make()
        rnd = fx.round(1)
        rnd.pick_player(fx.players[0])
        picked = checkpoints(fx.draft)[-1]
        self.assertEqual(rnd.committed_checkpoint_id, picked.pk)
        self.assertEqual(picked.choice_id, fx.players[0].pk)
        with self.assertRaises(ValueError):
            fx.round(2).pick_player(fx.players[0])
        self.assertEqual(len(checkpoints(fx.draft)), 2)
        self.assertIsNone(fx.round(2).choice_id)


class UndoAndRepickTests(HistoryFixtureMixin, TestCase):
    def test_undo_keeps_the_pick_and_repick_supersedes_it(self) -> None:
        fx = self.make()
        first_choice, second_choice = fx.players[0], fx.players[1]
        rnd = self.pick(1, first_choice)
        picked = checkpoints(fx.draft)[-1]

        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(fx.undo(fx.staff).status_code, 200)
        undone = checkpoints(fx.draft)[-1]
        self.assertEqual(undone.kind, "pick_undone")
        self.assertEqual(undone.round_id, rnd.pk)
        self.assertEqual(undone.context["superseded_checkpoint_id"], str(picked.pk))
        self.assertIsNone(fx.round(1).committed_checkpoint_id)
        self.assertNotIn(first_choice.pk, payload(undone, fx.teams[0])["member_ids"])
        kept = DraftCheckpoint.objects.get(pk=picked.pk)
        self.assertEqual(kept.choice_id, first_choice.pk)
        self.assertIn(first_choice.pk, payload(kept, fx.teams[0])["member_ids"])

        repick_round = self.pick(1, second_choice)
        repicked = checkpoints(fx.draft)[-1]
        self.assertEqual([c.sequence for c in checkpoints(fx.draft)], [1, 2, 3, 4])
        self.assertNotEqual(repicked.pk, picked.pk)
        self.assertEqual(repicked.choice_id, second_choice.pk)
        self.assertEqual(repicked.context["superseded_checkpoint_id"], str(picked.pk))
        self.assertEqual(repick_round.committed_checkpoint_id, repicked.pk)


class TimeoutSkipTests(HistoryFixtureMixin, TestCase):
    def test_snake_skip_records_original_order(self) -> None:
        fx = self.make(timer_enabled=True)
        fx.start()
        rnd1 = fx.round(1)
        DraftRound.objects.filter(pk=rnd1.pk).update(
            started_at=timezone.now() - timedelta(minutes=5),
            timed_out_at=timezone.now(),
        )
        draft = Draft.objects.nocache().get(pk=fx.draft.pk)
        before = checkpoints(draft)
        with transaction.atomic(), self.captureOnCommitCallbacks(execute=True):
            target = skip_turn(draft, DraftRound.objects.nocache().get(pk=rnd1.pk))
        after = checkpoints(draft)
        self.assertEqual(len(after), len(before) + 1)
        skipped = after[-1]
        self.assertEqual(skipped.kind, "pick_skipped")
        self.assertEqual(skipped.round_id, rnd1.pk)
        self.assertEqual(skipped.pick_number, 2)
        self.assertEqual(skipped.picker_id, fx.captains[0].pk)
        self.assertEqual(skipped.context["transition"]["from_pick_number"], 1)
        self.assertEqual(skipped.context["transition"]["next_round_id"], target.pk)
        self.assertEqual(skipped.context["rounds"][0]["round_id"], target.pk)
        self.assertEqual(before[0].context["rounds"][0]["round_id"], rnd1.pk)

    def test_unavailable_skip_records_nothing(self) -> None:
        fx = self.make(timer_enabled=True)
        fx.start()
        for n in range(1, 16):
            with self.captureOnCommitCallbacks(execute=True):
                fx.pick(fx.draft.active_round, fx.staff)
        count = len(checkpoints(fx.draft))
        last = fx.draft.active_round
        with transaction.atomic():
            self.assertIsNone(skip_turn(fx.draft, last))
        self.assertEqual(len(checkpoints(fx.draft)), count)


class RebuildAndRestartTests(HistoryFixtureMixin, TestCase):
    def setUp(self) -> None:
        self.make()
        self.client = APIClient()
        self.client.force_authenticate(self.fx.staff)

    def test_rebuild_appends_one_final_checkpoint(self) -> None:
        self.pick(1)
        self.pick(2)
        before = checkpoints(self.fx.draft)
        response = self.client.post(
            "/api/tournaments/draft-rebuild",
            {"tournament_pk": self.fx.tournament.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        after = checkpoints(self.fx.draft)
        self.assertEqual(len(after), len(before) + 1)
        self.assertEqual(after[-1].kind, "roster_rebuilt")
        self.assertEqual(
            [c.pk for c in after[:-1]], [c.pk for c in before], "history kept"
        )

    def test_restart_starts_a_new_run_and_keeps_the_old_one(self) -> None:
        self.pick(1)
        old_run = Draft.objects.nocache().get(pk=self.fx.draft.pk).active_run_id
        old = checkpoints(self.fx.draft)
        response = self.client.post(
            "/api/tournaments/init-draft",
            {"tournament_pk": self.fx.tournament.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        draft = Draft.objects.nocache().get(pk=self.fx.draft.pk)
        self.assertNotEqual(draft.active_run_id, old_run)
        self.assertEqual(
            DraftHistoryRun.objects.filter(draft_identity_id=draft.pk).count(), 2
        )
        [fresh] = checkpoints(draft)
        self.assertEqual(fresh.kind, "initialized")
        self.assertEqual(fresh.actor_id, self.fx.staff.pk)
        self.assertEqual(
            list(DraftCheckpoint.objects.filter(run_id=old_run).order_by("sequence")),
            old,
        )
        self.assertFalse(
            DraftRound.objects.filter(pk=old[-1].round_id).exists(),
            "restart replaced the live rounds",
        )


class LegacyDraftTests(HistoryFixtureMixin, TestCase):
    def test_underway_draft_resumes_at_the_next_boundary_only(self) -> None:
        fx = self.make()
        Draft.objects.filter(pk=fx.draft.pk).delete()
        draft = Draft.objects.create(tournament=fx.tournament, draft_style="snake")
        with draft_action():
            draft._build_rounds()
        fx.draft = Draft.objects.nocache().get(pk=draft.pk)
        self.assertIsNone(fx.draft.active_run_id)
        legacy_round_choice(fx.round(1), fx.players[0])
        Team.objects.get(pk=fx.teams[0].pk).members.add(fx.players[0])

        self.pick(2, fx.players[1])

        draft = Draft.objects.nocache().get(pk=draft.pk)
        run = DraftHistoryRun.objects.get(pk=draft.active_run_id)
        self.assertEqual(run.origin, "resumed_at_rollout")
        [resumed] = checkpoints(draft)
        self.assertEqual(resumed.kind, "pick_committed")
        self.assertEqual(resumed.round_id, fx.round(2).pk)
        self.assertIsNone(fx.round(1).committed_checkpoint_id)
        self.assertFalse(
            DraftCheckpoint.objects.filter(round_id=fx.round(1).pk).exists()
        )


class LiveDeletionTests(HistoryFixtureMixin, TestCase):
    def test_deleting_round_team_captain_and_choice_keeps_checkpoint_facts(
        self,
    ) -> None:
        fx = self.make()
        player = fx.players[0]
        rnd = self.pick(1, player)
        picked = checkpoints(fx.draft)[-1]
        frozen = (
            picked.context,
            picked.picker_id,
            picked.choice_id,
            picked.drafting_team_id,
        )
        state_ids = set(picked.team_state_ids().values())

        CustomUser.objects.get(pk=player.pk).delete()
        self.assertFalse(DraftRound.objects.filter(pk=rnd.pk).exists())
        Team.objects.get(pk=fx.teams[1].pk).delete()
        CustomUser.objects.get(pk=fx.captains[2].pk).delete()
        DraftRound.objects.filter(draft=fx.draft).delete()

        kept = DraftCheckpoint.objects.get(pk=picked.pk)
        self.assertEqual(
            (kept.context, kept.picker_id, kept.choice_id, kept.drafting_team_id),
            frozen,
        )
        self.assertEqual(
            TeamState.objects.filter(pk__in=state_ids).count(), len(state_ids)
        )
        self.assertTrue(
            DraftEvent.objects.filter(
                draft=fx.draft, event_type="player_picked"
            ).exists()
        )
