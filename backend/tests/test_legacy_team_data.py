from unittest.mock import patch

from django.db import connection
from django.test import TestCase

from app.models import CustomUser
from draft.models import DraftCheckpoint, DraftRound
from draft.round_writes import DraftActionRequired
from draft.tests.team_fixtures import TimedDraftFixture
from tests.legacy_team_data import (
    legacy_remove_member,
    legacy_rename,
    legacy_round_choice,
    legacy_round_facts,
    legacy_set_captain,
    legacy_set_deputy,
)
from tournament.models import Team, TeamState


class LegacyTeamDataTests(TestCase):
    def setUp(self) -> None:
        self.captain = CustomUser.objects.create_user(username="legacy_captain")
        self.outsider = CustomUser.objects.create_user(username="legacy_outsider")
        self.team = Team.objects.create(name="Legacy", captain=self.captain)
        self.team.members.add(self.captain)

    def test_helpers_preserve_old_states_and_guards(self) -> None:
        before = list(
            TeamState.objects.filter(team_identity_id=self.team.pk).values_list(
                "id", "payload"
            )
        )
        legacy_set_captain(self.team, self.outsider)
        legacy_set_deputy(self.team, self.outsider)
        legacy_remove_member(self.team, self.captain)
        legacy_rename(self.team, "Legacy renamed")
        self.team.refresh_from_db()
        self.assertEqual(self.team.name, "Legacy renamed")
        self.assertEqual(self.team.captain_id, self.outsider.pk)
        self.assertEqual(self.team.deputy_captain_id, self.outsider.pk)
        self.assertFalse(self.team.members.exists())
        self.assertEqual(
            list(
                TeamState.objects.filter(team_identity_id=self.team.pk).values_list(
                    "id", "payload"
                )
            ),
            before,
        )
        with self.assertRaisesMessage(RuntimeError, "related manager"):
            Team.members.through.objects.create(team=self.team, customuser=self.captain)
        with self.assertRaisesMessage(RuntimeError, "Tracked team writes"):
            Team.objects.filter(pk=self.team.pk).update(name="Bypass")

    def test_refuses_application_database(self) -> None:
        with patch.dict(
            connection.settings_dict, {"NAME": "/app/backend/data/prod.db.sqlite3"}
        ):
            with self.assertRaises(RuntimeError):
                legacy_set_captain(self.team, self.outsider)
        self.team.refresh_from_db()
        self.assertEqual(self.team.captain_id, self.captain.pk)

    def test_failure_does_not_disable_guards(self) -> None:
        with self.assertRaises(ValueError):
            legacy_set_deputy(self.team, self.captain, require_non_member=True)
        with self.assertRaisesMessage(RuntimeError, "related manager"):
            Team.members.through.objects.filter(team=self.team).delete()
        with self.assertRaisesMessage(RuntimeError, "Tracked team writes"):
            Team.objects.filter(pk=self.team.pk).update(captain=self.outsider)


class LegacyRoundDataTests(TestCase):
    def setUp(self) -> None:
        self.fx = TimedDraftFixture(prefix="lr", timer_enabled=False)

    def test_uncaptured_round_facts_leave_history_unavailable(self) -> None:
        before = list(DraftCheckpoint.objects.values_list("pk", "context"))
        rnd = self.fx.round(3)
        legacy_round_choice(rnd, self.fx.players[0])
        stored = DraftRound.objects.nocache().get(pk=rnd.pk)
        self.assertEqual(stored.choice_id, self.fx.players[0].pk)
        self.assertIsNone(stored.committed_checkpoint_id)
        self.assertEqual(
            list(DraftCheckpoint.objects.values_list("pk", "context")), before
        )
        with self.assertRaises(DraftActionRequired):
            DraftRound.objects.filter(pk=rnd.pk).update(choice=None)

    def test_refuses_rounds_with_recorded_history(self) -> None:
        rnd = self.fx.round(1)
        rnd.pick_player(self.fx.players[0])
        with self.assertRaises(ValueError):
            legacy_round_choice(rnd, None)
        with self.assertRaises(ValueError):
            legacy_round_facts(rnd, pick_number=5)
        with self.assertRaises(ValueError):
            legacy_round_facts(self.fx.round(2), committed_checkpoint_id=None)

    def test_refuses_application_database(self) -> None:
        with (
            patch.dict(
                connection.settings_dict, {"NAME": "/app/backend/test.db.sqlite3"}
            ),
            self.assertRaises(RuntimeError),
        ):
            legacy_round_choice(self.fx.round(2), self.fx.players[1])
        self.assertIsNone(self.fx.round(2).choice_id)
