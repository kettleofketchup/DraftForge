from typing import Any
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient, APIRequestFactory

from app.models import CustomUser
from draft.models import DraftCheckpoint, DraftHistoryRun, DraftRound
from draft.models.history import CheckpointKind
from org.models import OrgUserGameMmr
from tests.populate.team_history import (
    SCOPE_DRAFT,
    SCOPE_LINEUPS,
    TEAM_HISTORY_KEY,
    TEAM_HISTORY_TOURNAMENT_NAME,
    populate_team_history_data,
    team_history_test_data,
)
from tests.test_team_history import reset_team_history, team_history_data
from tournament.models import Game, GameLineupRevision, Team, Tournament
from tournament.models.game_lineup import LineupStatus

DATA_URL = f"/api/tests/team-history/{TEAM_HISTORY_KEY}/"
factory = APIRequestFactory()


class TeamHistoryPopulateTest(TestCase):
    data: dict[str, Any]

    def setUp(self) -> None:
        populate_team_history_data(force=True)
        populate_team_history_data(force=True)
        self.data = team_history_test_data()
        self.client = APIClient()

    def _get(self, url: str) -> dict[str, Any]:
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def _checkpoint(self, key: str) -> dict[str, Any]:
        return self._get(
            f"/api/draft/{self.data['draft_pk']}/checkpoints/"
            f"{self.data['checkpoints'][key]}/"
        )

    def _state(self, body: dict[str, Any], team_key: str) -> dict[str, Any]:
        team_id = str(self.data["teams"][team_key])
        state_id = body["checkpoint"]["team_states"][team_id]
        self.assertIsNotNone(state_id)
        return body["states"][state_id]["payload"]

    def test_force_rebuild_leaves_one_fixture(self) -> None:
        self.assertEqual(
            Tournament.objects.filter(name=TEAM_HISTORY_TOURNAMENT_NAME).count(), 1
        )
        self.assertEqual(set(self.data["checkpoints"]), {"pick_3", "pick_4"})
        before = self.data["tournament_pk"]
        populate_team_history_data(force=False)
        self.assertEqual(team_history_test_data()["tournament_pk"], before)

    def test_checkpoints_cover_every_team(self) -> None:
        body = self._checkpoint("pick_4")
        self.assertEqual(
            set(body["checkpoint"]["team_states"]),
            {str(pk) for pk in self.data["teams"].values()},
        )
        self.assertEqual(body["checkpoint"]["kind"], CheckpointKind.PICK_COMMITTED)
        self.assertEqual(body["checkpoint"]["pick_number"], 4)
        history = self._get(f"/api/draft/{self.data['draft_pk']}/history/")
        self.assertEqual(
            [c["id"] for c in history["checkpoints"]],
            [self.data["checkpoints"]["pick_3"], self.data["checkpoints"]["pick_4"]],
        )

    def test_pinned_states_keep_original_roster_leadership_name_and_rating(
        self,
    ) -> None:
        body = self._checkpoint("pick_4")
        alpha = self._state(body, "alpha")
        self.assertEqual(alpha["name"], self.data["original_names"]["alpha"])
        self.assertEqual(alpha["captain_id"], self.data["original_alpha"]["captain_pk"])
        self.assertEqual(
            alpha["deputy_captain_id"], self.data["original_alpha"]["deputy_pk"]
        )
        bravo = self._state(body, "bravo")
        rated = str(self.data["rated_pk"])
        self.assertEqual(
            bravo["draft_mmr_by_user_id"][rated], self.data["original_mmr"]
        )
        departed = self.data["departed_pk"]
        self.assertIsNotNone(departed)
        self.assertIn(departed, bravo["member_ids"])
        self.assertEqual(
            body["people"][str(departed)], {"pk": departed, "available": False}
        )
        charlie = self._state(body, "charlie")
        self.assertIn(self.data["substituted_out_pk"], charlie["member_ids"])
        self.assertNotIn(self.data["substitute_pk"], charlie["dropin_ids"])
        delta = self._state(body, "delta")
        self.assertIn(self.data["dropped_out_pk"], delta["member_ids"])

    def test_recorded_pools_freeze_the_rated_pool_player(self) -> None:
        history = self._get(f"/api/draft/{self.data['draft_pk']}/history/")
        for checkpoint in history["checkpoints"]:
            self.assertEqual(checkpoint["schema_version"], 2)
            self.assertEqual(checkpoint["available_pool"]["status"], "recorded_summary")
        for key in ("pick_3", "pick_4"):
            pool = self._checkpoint(key)["checkpoint"]["available_pool"]
            self.assertEqual(pool["status"], "recorded")
            self.assertEqual(pool["basis"], "before_pick")
        body = self._checkpoint("pick_4")
        players = {
            p["user_id"]: p["draft_mmr"]
            for p in body["checkpoint"]["available_pool"]["players"]
        }
        rated = self.data["pool_rated_pk"]
        self.assertEqual(players[rated], self.data["pool_original_mmr"])
        self.assertIn(self.data["dropped_out_pk"], players)
        self.assertEqual(
            self.data["pool_current_mmr"], self.data["pool_original_mmr"] + 700
        )
        self.assertEqual(
            OrgUserGameMmr.objects.nocache().get(org_user__user_id=rated).mmr,
            self.data["pool_current_mmr"],
        )

    def test_long_team_and_captain_names_are_recorded(self) -> None:
        long_names = self.data["long_names"]
        self.assertGreaterEqual(len(long_names["team"]), 40)
        self.assertGreaterEqual(len(long_names["captain"]), 40)
        body = self._checkpoint("pick_4")
        delta = self._state(body, "delta")
        self.assertEqual(delta["name"], long_names["team"])
        self.assertEqual(delta["captain_id"], long_names["captain_pk"])
        self.assertEqual(
            body["people"][str(long_names["captain_pk"])]["nickname"],
            long_names["captain"],
        )
        self.assertEqual(body["checkpoint"]["picker_id"], long_names["captain_pk"])

    def test_live_teams_show_the_later_changes(self) -> None:
        alpha = Team.objects.nocache().get(pk=self.data["teams"]["alpha"])
        self.assertEqual(alpha.name, self.data["renamed_alpha"])
        self.assertEqual(alpha.captain_id, self.data["current_alpha"]["captain_pk"])
        self.assertEqual(
            alpha.deputy_captain_id, self.data["current_alpha"]["deputy_pk"]
        )
        charlie = Team.objects.nocache().get(pk=self.data["teams"]["charlie"])
        self.assertTrue(
            charlie.members.nocache().filter(pk=self.data["substitute_pk"]).exists()
        )
        self.assertTrue(
            charlie.left_members.nocache()
            .filter(pk=self.data["substituted_out_pk"])
            .exists()
        )
        delta = Team.objects.nocache().get(pk=self.data["teams"]["delta"])
        self.assertFalse(
            delta.members.nocache().filter(pk=self.data["dropped_out_pk"]).exists()
        )
        self.assertFalse(
            CustomUser.objects.filter(pk=self.data["departed_pk"]).exists()
        )
        self.assertEqual(
            OrgUserGameMmr.objects.nocache()
            .get(org_user__user_id=self.data["rated_pk"])
            .mmr,
            self.data["current_mmr"],
        )

    def test_imported_rounds_stay_unavailable(self) -> None:
        legacy = DraftRound.objects.nocache().filter(
            pk__in=self.data["legacy_round_pks"]
        )
        self.assertEqual(legacy.count(), 2)
        self.assertTrue(all(r.choice_id for r in legacy))
        self.assertFalse(legacy.filter(committed_checkpoint__isnull=False).exists())
        self.assertFalse(
            DraftCheckpoint.objects.filter(
                round_id__in=self.data["legacy_round_pks"]
            ).exists()
        )
        rounds = {
            r["round_id"]: r for r in self._checkpoint("pick_4")["checkpoint"]["rounds"]
        }
        for pk in self.data["legacy_round_pks"]:
            self.assertEqual(
                rounds[pk]["history_availability"], "unavailable_pre_capture"
            )
        run = DraftHistoryRun.objects.get(pk=self.data["run_id"])
        self.assertEqual(run.origin, "resumed_at_rollout")

    def test_locked_game_pins_both_original_sides(self) -> None:
        lineups = self.data["lineups"]
        game = Game.objects.nocache().get(pk=lineups["locked_game_pk"])
        self.assertEqual(game.historical_lineup_status, LineupStatus.LOCKED)
        self.assertEqual(game.lineup_version, 1)
        body = self._get(f"/api/game/{game.pk}/lineup/history/")
        self.assertEqual(body["active_revision_id"], lineups["locked_revision_id"])
        [revision] = body["revisions"]
        self.assertNotIn("actor_id", revision)
        self.assertNotIn("reason", revision)
        radiant = body["states"][revision["radiant_state_id"]]["payload"]
        self.assertEqual(radiant["name"], lineups["original_names"]["alpha"])
        self.assertEqual(radiant["captain_id"], lineups["original_alpha_captain_pk"])
        dire = body["states"][revision["dire_state_id"]]["payload"]
        self.assertIsNotNone(lineups["departed_pk"])
        self.assertIn(lineups["departed_pk"], dire["member_ids"])
        alpha = Team.objects.nocache().get(pk=lineups["teams"]["alpha"])
        self.assertEqual(alpha.name, lineups["renamed_alpha"])
        self.assertEqual(alpha.captain_id, lineups["current_alpha_captain_pk"])

    def test_unknown_game_has_no_recorded_lineup(self) -> None:
        game = Game.objects.nocache().get(pk=self.data["lineups"]["unknown_game_pk"])
        self.assertEqual(
            game.historical_lineup_status, LineupStatus.UNKNOWN_PRE_ROLLOUT
        )
        self.assertIsNone(game.active_lineup_id)
        self.assertFalse(
            GameLineupRevision.objects.filter(game_identity_id=game.pk).exists()
        )
        body = self._get(f"/api/game/{game.pk}/lineup/history/")
        self.assertEqual(body["revisions"], [])
        self.assertIsNone(body["active_revision_id"])

    def test_scoped_rebuild_leaves_the_other_scope(self) -> None:
        populate_team_history_data(force=True, scopes=frozenset({SCOPE_LINEUPS}))
        after = team_history_test_data()
        self.assertEqual(after["tournament_pk"], self.data["tournament_pk"])
        self.assertEqual(after["checkpoints"], self.data["checkpoints"])
        self.assertNotEqual(
            after["lineups"]["tournament_pk"], self.data["lineups"]["tournament_pk"]
        )
        populate_team_history_data(force=True, scopes=frozenset({SCOPE_DRAFT}))
        final = team_history_test_data()
        self.assertEqual(final["lineups"], after["lineups"])
        self.assertNotEqual(final["tournament_pk"], after["tournament_pk"])
        with self.assertRaises(ValueError):
            populate_team_history_data(force=True, scopes=frozenset({"other"}))

    def test_restart_keeps_both_runs(self) -> None:
        restart = self.data["restart"]
        self.assertEqual(len(restart["run_ids"]), 2)
        history = self._get(f"/api/draft/{restart['draft_pk']}/history/")
        self.assertEqual(history["run_id"], restart["run_ids"][1])
        self.assertEqual(
            {run["id"] for run in history["runs"]}, set(restart["run_ids"])
        )
        kinds = [c["kind"] for c in history["checkpoints"]]
        self.assertEqual(
            kinds, [CheckpointKind.INITIALIZED, CheckpointKind.PICK_COMMITTED]
        )

    @patch("tests.test_team_history.isTestEnvironment", return_value=True)
    def test_endpoints_return_the_lookup(self, _env: object) -> None:
        response = team_history_data(factory.get(DATA_URL), key=TEAM_HISTORY_KEY)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, self.data)
        response = reset_team_history(
            factory.post(f"{DATA_URL}reset/"), key=TEAM_HISTORY_KEY
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.data["tournament_pk"], self.data["tournament_pk"])
        other = team_history_data(factory.get(DATA_URL), key="other")
        self.assertEqual(other.status_code, 404)
        bad = reset_team_history(
            factory.post(f"{DATA_URL}reset/", {"scope": "other"}, format="json"),
            key=TEAM_HISTORY_KEY,
        )
        self.assertEqual(bad.status_code, 400)
        lineups = reset_team_history(
            factory.post(f"{DATA_URL}reset/", {"scope": SCOPE_LINEUPS}, format="json"),
            key=TEAM_HISTORY_KEY,
        )
        self.assertEqual(lineups.status_code, 200)
        self.assertEqual(lineups.data["tournament_pk"], response.data["tournament_pk"])

    def test_endpoints_hidden_outside_test_environment(self) -> None:
        with patch("tests.test_team_history.isTestEnvironment", return_value=False):
            get = team_history_data(factory.get(DATA_URL), key=TEAM_HISTORY_KEY)
            post = reset_team_history(
                factory.post(f"{DATA_URL}reset/"), key=TEAM_HISTORY_KEY
            )
        self.assertEqual(get.status_code, 404)
        self.assertEqual(post.status_code, 404)
