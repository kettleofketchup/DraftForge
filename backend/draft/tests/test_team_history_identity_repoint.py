"""Account merges and leadership changes move live rounds, never recorded history."""

import itertools
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.models import Draft, DraftCheckpoint, DraftRound
from draft.round_writes import DraftActionRequired
from draft.tests.team_fixtures import TimedDraftFixture
from events.tests.actors import SYSTEM
from org.views import ClaimRequestViewSet
from tests.legacy_team_data import legacy_round_facts
from tournament.models import TeamState
from tournament.models.team_log import TeamLogVia
from tournament.services.team_management import set_captain
from user.discord_accounts import merge_discord_accounts
from user.models import PositionsModel

_discord_ids = itertools.count(606600)


def frozen(draft: Draft) -> list[tuple]:
    return [
        (c.pk, c.sequence, c.picker_id, c.choice_id, c.drafting_team_id, c.context)
        for c in DraftCheckpoint.objects.filter(
            run__draft_identity_id=draft.pk
        ).order_by("sequence")
    ]


class RepointFixture:
    def setUp(self) -> None:
        self.fx = TimedDraftFixture(prefix="rp", timer_enabled=False)
        for n, player in ((1, self.fx.players[0]), (2, self.fx.players[1])):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.fx.pick(self.fx.round(n), self.fx.staff, player)
            self.assertEqual(response.status_code, 201, response.data)
        self.before = frozen(self.fx.draft)
        self.state_ids = set(TeamState.objects.values_list("pk", flat=True))

    def new_account(self, name: str) -> CustomUser:
        return CustomUser.objects.create(
            username=name,
            discordId=str(next(_discord_ids)),
            positions=PositionsModel.objects.create(),
        )

    def rounds_of(self, user_id: int) -> tuple[list[int], list[int]]:
        rounds = DraftRound.objects.nocache().filter(draft=self.fx.draft)
        return (
            sorted(
                rounds.filter(captain_id=user_id).values_list("pick_number", flat=True)
            ),
            sorted(
                rounds.filter(choice_id=user_id).values_list("pick_number", flat=True)
            ),
        )

    def assert_history_untouched(self) -> None:
        self.assertEqual(frozen(self.fx.draft), self.before)
        self.assertTrue(
            self.state_ids <= set(TeamState.objects.values_list("pk", flat=True)),
            "recorded states survive",
        )


class ClaimRepointTests(RepointFixture, TestCase):
    def claim(self, claimer: CustomUser, target: CustomUser) -> None:
        ClaimRequestViewSet()._merge_profiles(claimer, target, actor=SYSTEM)

    def test_claim_repoints_completed_and_unpicked_rounds(self) -> None:
        target = self.fx.captains[1]
        target_id = target.pk
        captained, _ = self.rounds_of(target_id)
        self.assertIn(2, captained)
        claimer = self.new_account("rp_claimer")
        round_count = DraftRound.objects.filter(draft=self.fx.draft).count()

        self.claim(claimer, target)

        self.assertEqual(self.rounds_of(claimer.pk)[0], captained)
        self.assertFalse(CustomUser.objects.filter(pk=target_id).exists())
        self.assertEqual(
            DraftRound.objects.filter(draft=self.fx.draft).count(), round_count
        )
        self.assert_history_untouched()
        picked = DraftCheckpoint.objects.get(round_id=self.fx.round(2).pk)
        self.assertEqual(picked.picker_id, target_id)

    def test_claim_repoints_choice_instead_of_deleting_the_round(self) -> None:
        target = self.fx.players[0]
        claimer = self.new_account("rp_choice_claimer")

        self.claim(claimer, target)

        self.assertEqual(self.rounds_of(claimer.pk)[1], [1])
        self.assertEqual(self.fx.round(1).choice_id, claimer.pk)
        self.assert_history_untouched()

    def test_identity_repoint_failure_rolls_back_entire_merge(self) -> None:
        target = self.fx.captains[1]
        captained, _ = self.rounds_of(target.pk)
        claimer = self.new_account("rp_failing_claimer")
        with (
            patch(
                "org.profile_merge._merge_profile_records",
                side_effect=RuntimeError("merge failed"),
            ),
            self.assertRaises(RuntimeError),
        ):
            self.claim(claimer, target)
        self.assertEqual(self.rounds_of(target.pk)[0], captained)
        self.assertEqual(self.rounds_of(claimer.pk), ([], []))
        self.assert_history_untouched()


class AccountMergeRepointTests(RepointFixture, TestCase):
    def test_account_merge_repoints_captain_and_choice(self) -> None:
        drop = self.fx.captains[2]
        drop_id = drop.pk
        keep = self.new_account("rp_keep")
        legacy_round_facts(self.fx.round(16), choice_id=drop_id)
        captained, _ = self.rounds_of(drop_id)

        merge_discord_accounts(keep, drop)

        self.assertEqual(self.rounds_of(keep.pk), (captained, [16]))
        self.assertEqual(self.rounds_of(drop_id), ([], []))
        self.assert_history_untouched()

    def test_already_merged_accounts_are_a_noop(self) -> None:
        keep = self.fx.captains[3]
        self.assertEqual(merge_discord_accounts(keep, keep), keep)
        self.assert_history_untouched()

    def test_identity_repoint_preserves_checkpoint_facts_and_state_ids(self) -> None:
        drop = self.fx.players[1]
        drop_id = drop.pk
        keep = self.new_account("rp_keep_choice")
        picked = DraftCheckpoint.objects.get(round_id=self.fx.round(2).pk)
        team_state = TeamState.objects.get(
            pk=picked.team_state_ids()[picked.drafting_team_id]
        )

        pool = picked.available_pool
        pool_ids = [row["user_id"] for row in pool["players"]]
        self.assertIn(drop_id, pool_ids)

        merge_discord_accounts(keep, drop)

        self.assertEqual(self.fx.round(2).choice_id, keep.pk)
        self.assert_history_untouched()
        self.assertEqual(
            TeamState.objects.get(pk=team_state.pk).payload, team_state.payload
        )
        self.assertIn(drop_id, team_state.payload["member_ids"])
        kept = DraftCheckpoint.objects.get(pk=picked.pk).available_pool
        self.assertEqual(kept, pool)
        self.assertNotIn(keep.pk, [row["user_id"] for row in kept["players"]])

    def test_merge_failure_rolls_back_the_repoint(self) -> None:
        drop = self.fx.captains[2]
        keep = self.new_account("rp_keep_failing")
        captained, _ = self.rounds_of(drop.pk)
        with (
            patch(
                "user.discord_accounts.merge_user_signups",
                side_effect=RuntimeError("merge failed"),
            ),
            self.assertRaises(RuntimeError),
        ):
            merge_discord_accounts(keep, drop)
        self.assertEqual(self.rounds_of(drop.pk)[0], captained)
        self.assert_history_untouched()


class LeadershipFollowTests(RepointFixture, TestCase):
    def test_new_captain_takes_picked_and_unpicked_rounds(self) -> None:
        team = self.fx.teams[0]
        old = self.fx.captains[0]
        new = self.fx.players[0]
        captained, _ = self.rounds_of(old.pk)

        change = set_captain(
            team, new, actor=self.fx.staff, via=TeamLogVia.WEB, reason="r"
        )

        self.assertEqual(self.rounds_of(new.pk)[0], captained)
        self.assertEqual(change.log.details["draft_rounds_updated"], 4)
        self.assertEqual(change.log.details["draft_picked_rounds_updated"], 1)
        self.assertEqual(self.fx.round(1).drafting_team_id, team.pk)
        self.assert_history_untouched()
        self.assertEqual(
            DraftCheckpoint.objects.get(round_id=self.fx.round(1).pk).picker_id,
            old.pk,
        )


class RoundWriteGuardTests(RepointFixture, TestCase):
    def test_round_bulk_and_save_writes_without_owner_rejected(self) -> None:
        rnd = self.fx.round(3)
        player = self.fx.players[2]
        rnd.choice = player
        with self.assertRaises(DraftActionRequired):
            rnd.save()
        rnd.refresh_from_db()
        rounds = DraftRound.objects.filter(pk=rnd.pk)
        for attempt in (
            lambda: rounds.update(choice=player),
            lambda: rounds.update(captain=player),
            lambda: rounds.update(pick_number=99),
            lambda: DraftRound.objects.bulk_update([rnd], ["choice"]),
            lambda: DraftRound.objects.bulk_create(
                [DraftRound(draft=self.fx.draft, pick_number=99, choice=player)]
            ),
            lambda: DraftRound.objects.create(
                draft=self.fx.draft, pick_number=99, choice=player
            ),
            lambda: DraftRound._base_manager.filter(pk=rnd.pk).update(choice=player),
        ):
            with self.assertRaises(DraftActionRequired):
                attempt()
        self.assertIsNone(self.fx.round(3).choice_id)
        self.assert_history_untouched()

    def test_timing_and_setup_writes_stay_allowed(self) -> None:
        rnd = self.fx.round(3)
        DraftRound.objects.filter(pk=rnd.pk).update(started_at=timezone.now())
        rnd.refresh_from_db()
        rnd.grace_time_ms = 1234
        rnd.save()
        rnd.save(update_fields=["grace_time_ms"])
        DraftRound.objects.create(
            draft=self.fx.draft, captain=self.fx.captains[0], pick_number=99
        )

    def test_generic_round_api_rejects_assignments(self) -> None:
        client = APIClient()
        client.force_authenticate(self.fx.staff)
        rnd = self.fx.round(3)
        for body in (
            {"choice_id": self.fx.players[2].pk},
            {"captain_id": self.fx.captains[1].pk},
            {"pick_number": 40},
        ):
            with self.subTest(body=body):
                response = client.patch(
                    f"/api/draftrounds/{rnd.pk}/", body, format="json"
                )
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(response.json()["code"], ["use_draft_action"])
        self.assertEqual(self.fx.round(3).captain_id, rnd.captain_id)
        self.assertIsNone(self.fx.round(3).choice_id)

    def test_stale_draft_full_save_keeps_history_pointer(self) -> None:
        stale = Draft.objects.nocache().get(pk=self.fx.draft.pk)
        with self.captureOnCommitCallbacks(execute=True):
            self.fx.pick(self.fx.round(3), self.fx.staff, self.fx.players[2])
        fresh = Draft.objects.nocache().get(pk=self.fx.draft.pk)
        stale.save()
        after = Draft.objects.nocache().get(pk=self.fx.draft.pk)
        self.assertEqual(
            (after.active_run_id, after.history_sequence),
            (fresh.active_run_id, fresh.history_sequence),
        )
        self.assertEqual(after.history_sequence, 4)
