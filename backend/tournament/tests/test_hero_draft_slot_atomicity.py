from unittest.mock import patch

from django.db import models
from django.db.models.signals import post_save
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient
from structlog.testing import capture_logs

from draft.models import HeroDraft, HeroDraftChatMembership
from draft.tests.test_configuration_reset import ResetFixture
from tournament.models import Game


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class SlotAtomicityTests(ResetFixture, TestCase):
    def test_slot_replacement_preserves_snapshot_after_fixture_successor(self) -> None:
        draft = self.make_draft(synthetic=True)
        snapshot = draft.draft_config
        messages = list(draft.chat_messages.values())
        continuous = list(
            HeroDraftChatMembership.objects.filter(
                draft=draft, team=self.teams[0]
            ).values()
        )
        departed = HeroDraftChatMembership.objects.get(draft=draft, team=self.teams[1])
        self.bind("synthetic-v2")
        with self.captureOnCommitCallbacks(execute=True):
            self.game.dire_team = self.teams[2]
            self.game.save()
        draft.refresh_from_db()
        self.assertEqual(draft.draft_config, snapshot)
        self.assertEqual(draft.configuration_revision, 2)
        self.assertEqual(draft.rounds.count(), 0)
        self.assertEqual(list(draft.chat_messages.values()), messages)
        self.assertEqual(
            list(
                HeroDraftChatMembership.objects.filter(
                    draft=draft, team=self.teams[0]
                ).values()
            ),
            continuous,
        )
        departed.refresh_from_db()
        self.assertIsNotNone(departed.left_at)
        self.assertTrue(
            HeroDraftChatMembership.objects.filter(
                draft=draft, team=self.teams[2], left_at__isnull=True
            ).exists()
        )

    def test_excluded_slot_in_update_fields_does_not_reset(self) -> None:
        draft = self.make_draft()
        self.game.dire_team = self.teams[2]
        self.game.round = 2
        self.game.save(update_fields=(field for field in ["round"]))
        self.game.refresh_from_db()
        self.assertEqual(self.game.dire_team_id, self.teams[1].pk)
        self.assertEqual(draft.rounds.count(), 1)
        self.assertEqual(
            draft.draft_teams.order_by("pk").last().tournament_team_id, self.teams[1].pk
        )

    def test_failure_after_reset_rolls_back_game_and_draft(self) -> None:
        draft = self.make_draft()
        before = HeroDraft.objects.filter(pk=draft.pk).values().get()
        memberships = list(HeroDraftChatMembership.objects.filter(draft=draft).values())

        def fail(sender: type, instance: Game, **kwargs: object) -> None:
            raise RuntimeError("injected after reset")

        post_save.connect(fail, sender=Game)
        self.addCleanup(post_save.disconnect, fail, sender=Game)
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with self.assertRaisesRegex(RuntimeError, "injected after reset"):
                self.game.dire_team = self.teams[2]
                self.game.save()
        self.game.refresh_from_db()
        self.assertEqual(self.game.dire_team_id, self.teams[1].pk)
        self.assertEqual(HeroDraft.objects.filter(pk=draft.pk).values().get(), before)
        self.assertEqual(draft.rounds.count(), 1)
        self.assertEqual(
            list(HeroDraftChatMembership.objects.filter(draft=draft).values()),
            memberships,
        )
        self.assertEqual(callbacks, [])

    def test_corrupt_snapshot_invalidates_without_rejecting_slot(self) -> None:
        draft = self.make_draft()
        models.QuerySet.update(HeroDraft.objects.filter(pk=draft.pk), draft_config={})
        with (
            patch("draft.signals._broadcast_draft_event") as broadcast,
            capture_logs() as logs,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.game.dire_team = self.teams[2]
            self.game.save()
        self.assertTrue(
            any(
                row["event"] == "herodraft_invalidated_corrupt_snapshot"
                and row["draft_id"] == draft.pk
                for row in logs
            )
        )
        self.assertFalse(draft.chat_messages.exists())
        broadcast.assert_called_once_with(draft.pk, "draft_invalidated", self.game.pk)
        self.game.refresh_from_db()
        self.assertEqual(self.game.dire_team_id, self.teams[2].pk)
        self.assertFalse(HeroDraft.objects.filter(pk=draft.pk).exists())

    def test_null_slot_deletes_draft(self) -> None:
        draft = self.make_draft()
        self.game.dire_team = None
        self.game.save()
        self.assertFalse(HeroDraft.objects.filter(pk=draft.pk).exists())

    def test_backfilled_dota_snapshot_survives_deadlock_slot_write(self) -> None:
        draft = self.make_draft()
        snapshot = draft.draft_config
        self.owner.game_type = 2
        self.owner.save()
        self.game.dire_team = self.teams[2]
        self.game.save()
        draft.refresh_from_db()
        self.assertEqual(draft.draft_config, snapshot)
        self.assertEqual(draft.configuration_revision, 2)

    def test_partial_slot_save_does_not_adopt_other_dirty_slot(self) -> None:
        draft = self.make_draft()
        self.game.radiant_team = self.teams[2]
        self.game.dire_team = self.teams[0]
        self.game.save(update_fields=["radiant_team"])
        self.game.refresh_from_db()
        self.assertEqual(self.game.dire_team_id, self.teams[1].pk)
        self.assertEqual(
            set(draft.draft_teams.values_list("tournament_team_id", flat=True)),
            {self.teams[2].pk, self.teams[1].pk},
        )


class AutocommitSlotTests(ResetFixture, TransactionTestCase):
    def test_failure_after_reset_rolls_back_outside_atomic(self) -> None:
        draft = self.make_draft()
        before = list(HeroDraftChatMembership.objects.filter(draft=draft).values())

        def fail(sender: type, instance: Game, **kwargs: object) -> None:
            raise RuntimeError("autocommit failure")

        post_save.connect(fail, sender=Game)
        self.addCleanup(post_save.disconnect, fail, sender=Game)
        with patch("draft.signals._broadcast_draft_event") as broadcast:
            with self.assertRaisesRegex(RuntimeError, "autocommit failure"):
                self.game.dire_team = self.teams[2]
                self.game.save()
        broadcast.assert_not_called()
        self.game.refresh_from_db()
        draft.refresh_from_db()
        self.assertEqual(self.game.dire_team_id, self.teams[1].pk)
        self.assertEqual(draft.configuration_revision, 1)
        self.assertEqual(draft.rounds.count(), 1)
        self.assertEqual(
            list(HeroDraftChatMembership.objects.filter(draft=draft).values()), before
        )


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class HistoricalHeroDraftBracketTests(ResetFixture, TestCase):
    draft: HeroDraft
    snapshot: dict[str, object]

    def deadlock_with_historical_draft(self) -> None:
        self.draft = self.make_draft()
        self.snapshot = self.draft.draft_config
        self.owner.game_type = 2
        self.owner.save()
        self.client = APIClient()
        self.client.force_authenticate(self.staff)

    def assert_historical_reset(self) -> None:
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.draft_config, self.snapshot)
        self.assertEqual(self.draft.configuration_revision, 2)
        self.assertEqual(self.draft.rounds.count(), 0)
        self.assertEqual(self.draft.events.count(), 1)

    def test_save_bracket_preserves_backfilled_dota_in_deadlock(self) -> None:
        self.deadlock_with_historical_draft()
        response = self.client.post(
            f"/api/bracket/tournaments/{self.owner.pk}/save/",
            {
                "matches": [
                    {
                        "id": "w-1-0",
                        "round": 1,
                        "position": 0,
                        "bracketType": "winners",
                        "eliminationType": "double",
                        "radiantTeam": {"pk": self.teams[0].pk},
                        "direTeam": {"pk": self.teams[2].pk},
                        "status": "pending",
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assert_historical_reset()

    def test_advance_winner_preserves_backfilled_dota_in_deadlock(self) -> None:
        self.deadlock_with_historical_draft()
        upstream = Game.objects.create(
            tournament=self.owner,
            radiant_team=self.teams[2],
            dire_team=self.teams[0],
            round=1,
            position=1,
            next_game=self.game,
            next_game_slot="dire",
        )
        response = self.client.post(
            f"/api/bracket/games/{upstream.pk}/advance-winner/",
            {"winner": "radiant"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assert_historical_reset()

    def test_fresh_bracket_request_keeps_bound_synthetic_snapshot(self) -> None:
        draft = self.make_draft(synthetic=True)
        snapshot = draft.draft_config
        self.bind("synthetic-v2")
        client = APIClient()
        client.force_authenticate(self.staff)
        response = client.post(
            f"/api/bracket/tournaments/{self.owner.pk}/save/",
            {
                "matches": [
                    {
                        "id": "w-1-0",
                        "round": 1,
                        "position": 0,
                        "bracketType": "winners",
                        "eliminationType": "double",
                        "radiantTeam": {"pk": self.teams[0].pk},
                        "direTeam": {"pk": self.teams[2].pk},
                        "status": "pending",
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        draft.refresh_from_db()
        self.assertEqual(draft.draft_config, snapshot)
        self.assertEqual(draft.configuration_revision, 2)
