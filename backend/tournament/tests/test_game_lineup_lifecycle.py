from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.response import Response
from rest_framework.test import APIClient

from org.models import OrgUserGameMmr
from tournament.models import Game, GameLineupRevision, TeamLog, TeamState
from tournament.models.game_lineup import LineupKind, LineupStatus
from tournament.models.team_log import TeamLogVia
from tournament.services.game_lifecycle import LineupError
from tournament.services.game_lineup import correct_game_lineup, lock_game_lineup
from tournament.services.team_management import rename
from tournament.tests.game_lineup_fixtures import LineupFixture, latest_state


def _fresh(game: Game) -> Game:
    return Game.objects.nocache().get(pk=game.pk)


@override_settings(CACHEOPS_ENABLED=False)
class GameLineupLockTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("gll")
        self.game = self.fx.game()

    def lock(self, version: int = 0) -> GameLineupRevision:
        return lock_game_lineup(
            self.game.pk, expected_version=version, actor_id=self.fx.staff.pk
        )

    def test_new_pending_game_is_a_live_preview(self) -> None:
        game = _fresh(self.game)
        self.assertEqual(game.historical_lineup_status, LineupStatus.LIVE_PREVIEW)
        self.assertIsNone(game.active_lineup_id)
        self.assertEqual(game.lineup_version, 0)
        self.assertFalse(GameLineupRevision.objects.exists())

    def test_explicit_lock_pins_both_latest_states(self) -> None:
        revision = self.lock()
        self.assertEqual(revision.version, 1)
        self.assertEqual(revision.kind, LineupKind.EXPLICIT_LOCK)
        self.assertEqual(revision.radiant_state, latest_state(self.fx.teams[0].pk))
        self.assertEqual(revision.dire_state, latest_state(self.fx.teams[1].pk))
        self.assertEqual(
            (revision.tournament_id, revision.league_id, revision.organization_id),
            (self.fx.tournament.pk, self.fx.league.pk, self.fx.org.pk),
        )
        game = _fresh(self.game)
        self.assertEqual(game.active_lineup_id, revision.pk)
        self.assertEqual(game.lineup_version, 1)
        self.assertEqual(game.historical_lineup_status, LineupStatus.LOCKED)

    def test_repeated_compatible_lock_reuses_the_pair(self) -> None:
        first = self.lock()
        again = self.lock(version=1)
        self.assertEqual(again.pk, first.pk)
        self.assertEqual(GameLineupRevision.objects.count(), 1)

    def test_lock_requires_both_teams(self) -> None:
        bye = self.fx.game(dire_team=None, position=1)
        with self.assertRaises(LineupError) as caught:
            lock_game_lineup(bye.pk, expected_version=0, actor_id=self.fx.staff.pk)
        self.assertEqual(caught.exception.code, "lineup_requires_both_teams")
        self.assertEqual(caught.exception.status_code, 400)

    def test_stale_version_changes_nothing(self) -> None:
        states, logs = TeamState.objects.count(), TeamLog.objects.count()
        with self.assertRaises(LineupError) as caught:
            self.lock(version=3)
        self.assertEqual(caught.exception.code, "stale_lineup_version")
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(
            (TeamState.objects.count(), TeamLog.objects.count()), (states, logs)
        )
        self.assertIsNone(_fresh(self.game).active_lineup_id)

    def test_lock_captures_rating_refresh_as_lineup_capture(self) -> None:
        member = self.fx.members[0]
        OrgUserGameMmr.objects.filter(org_user__user=member).update(mmr=4500)
        before = latest_state(self.fx.teams[0].pk)
        revision = self.lock()
        self.assertNotEqual(revision.radiant_state_id, before.pk)
        self.assertEqual(
            revision.radiant_state.payload["draft_mmr_by_user_id"][str(member.pk)],
            4500,
        )
        self.assertTrue(
            TeamLog.objects.filter(
                after_state=revision.radiant_state, action="lineup_capture"
            ).exists()
        )

    def test_pinned_states_do_not_follow_later_team_edits(self) -> None:
        revision = self.lock()
        frozen = dict(revision.radiant_state.payload)
        team = self.fx.teams[0]
        rename(team, "Renamed later", actor=self.fx.staff, via=TeamLogVia.WEB)
        team.members.remove(self.fx.members[0])
        revision.refresh_from_db()
        self.assertEqual(revision.radiant_state.payload, frozen)
        self.assertEqual(_fresh(self.game).active_lineup_id, revision.pk)


@override_settings(CACHEOPS_ENABLED=False)
class GameLifecycleTransitionTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("glt")
        self.game = self.fx.game()
        self.client = APIClient()
        self.client.force_authenticate(self.fx.staff)

    def test_pending_to_live_pins_before_status_commit(self) -> None:
        self.game.status = "live"
        self.game.save()
        game = _fresh(self.game)
        self.assertEqual(game.active_lineup.kind, LineupKind.AUTOMATIC_START)
        self.assertEqual(game.lineup_version, 1)

    def test_live_after_explicit_lock_reuses_it(self) -> None:
        revision = lock_game_lineup(
            self.game.pk, expected_version=0, actor_id=self.fx.staff.pk
        )
        game = _fresh(self.game)
        game.status = "live"
        game.save(update_fields=["status"])
        self.assertEqual(_fresh(self.game).active_lineup_id, revision.pk)
        self.assertEqual(GameLineupRevision.objects.count(), 1)

    def test_status_only_save_persists_new_pin_fields(self) -> None:
        self.game.status = "live"
        self.game.save(update_fields=["status"])
        game = _fresh(self.game)
        self.assertIsNotNone(game.active_lineup_id)
        self.assertEqual(game.lineup_version, 1)
        self.assertEqual(game.historical_lineup_status, LineupStatus.LOCKED)

    def test_stale_instance_cannot_clobber_or_duplicate_pin(self) -> None:
        stale = _fresh(self.game)
        revision = lock_game_lineup(
            self.game.pk, expected_version=0, actor_id=self.fx.staff.pk
        )
        stale.status = "live"
        stale.save(update_fields=["status"])
        stale.gameid = 55
        stale.save()
        game = _fresh(self.game)
        self.assertEqual(game.active_lineup_id, revision.pk)
        self.assertEqual(game.lineup_version, 1)
        self.assertEqual(game.status, "live")
        self.assertEqual(GameLineupRevision.objects.count(), 1)

    def test_direct_completion_pins_unplayed_result_and_unset_keeps_it(self) -> None:
        url = f"/api/bracket/games/{self.game.pk}/advance-winner/"
        response = self.client.post(url, {"winner": "radiant"}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        game = _fresh(self.game)
        revision = game.active_lineup
        self.assertEqual(revision.kind, LineupKind.UNPLAYED_RESULT)
        self.fx.teams[0].members.remove(self.fx.members[0])
        response = self.client.post(url, {"winner": None}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        game = _fresh(self.game)
        self.assertEqual(game.status, "pending")
        self.assertEqual(game.active_lineup_id, revision.pk)
        self.assertEqual(GameLineupRevision.objects.count(), 1)

    def test_pinned_pair_change_requires_correction(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        game = _fresh(self.game)
        game.dire_team = self.fx.teams[2]
        with self.assertRaises(LineupError) as caught:
            game.save()
        self.assertEqual(caught.exception.code, "lineup_correction_required")
        self.assertEqual(_fresh(self.game).dire_team_id, self.fx.teams[1].pk)

    def save_bracket(self, **match: object) -> Response:
        payload: dict[str, object] = {
            "id": "w-1-0",
            "round": 1,
            "position": 0,
            "bracketType": "winners",
            "radiantTeam": {"pk": self.fx.teams[0].pk},
            "direTeam": {"pk": self.fx.teams[1].pk},
            "status": "pending",
        }
        payload.update(match)
        return self.client.post(
            f"/api/bracket/tournaments/{self.fx.tournament.pk}/save/",
            {"matches": [payload]},
            format="json",
        )

    def place_in_bracket(self) -> None:
        self.game.bracket_type, self.game.round, self.game.position = "winners", 1, 0
        self.game.save()

    def assert_bracket_save_revision(
        self, first: GameLineupRevision, radiant: int, dire: int
    ) -> GameLineupRevision:
        game = _fresh(self.game)
        revision = game.active_lineup
        self.assertEqual(revision.kind, LineupKind.BRACKET_SAVE)
        self.assertEqual((revision.version, revision.previous_id), (2, first.pk))
        self.assertEqual(revision.actor_id, self.fx.staff.pk)
        self.assertEqual(
            (revision.radiant_team_identity_id, revision.dire_team_identity_id),
            (radiant, dire),
        )
        self.assertEqual((game.radiant_team_id, game.dire_team_id), (radiant, dire))
        self.assertEqual(game.lineup_version, 2)
        self.assertEqual(game.historical_lineup_status, LineupStatus.LOCKED)
        kept = GameLineupRevision.objects.get(pk=first.pk)
        self.assertEqual(
            (kept.version, kept.kind, kept.dire_team_identity_id),
            (1, first.kind, first.dire_team_identity_id),
        )
        return revision

    def test_bracket_save_pair_change_on_pinned_game_records_revision(self) -> None:
        self.place_in_bracket()
        first = lock_game_lineup(
            self.game.pk, expected_version=0, actor_id=self.fx.staff.pk
        )
        response = self.save_bracket(direTeam={"pk": self.fx.teams[2].pk})
        self.assertEqual(response.status_code, 200, response.content)
        self.assert_bracket_save_revision(
            first, self.fx.teams[0].pk, self.fx.teams[2].pk
        )

    def test_bracket_save_over_completed_game_records_revision(self) -> None:
        self.place_in_bracket()
        url = f"/api/bracket/games/{self.game.pk}/advance-winner/"
        response = self.client.post(url, {"winner": "radiant"}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        first = _fresh(self.game).active_lineup
        self.assertEqual(first.kind, LineupKind.UNPLAYED_RESULT)
        response = self.save_bracket(
            radiantTeam={"pk": self.fx.teams[2].pk},
            direTeam={"pk": self.fx.teams[0].pk},
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assert_bracket_save_revision(
            first, self.fx.teams[2].pk, self.fx.teams[0].pk
        )
        game = _fresh(self.game)
        self.assertEqual(game.status, "pending")
        self.assertIsNone(game.winning_team_id)
        self.assertEqual(GameLineupRevision.objects.count(), 2)

    def test_bracket_save_clearing_a_pinned_side_records_no_pair(self) -> None:
        self.place_in_bracket()
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        response = self.save_bracket(direTeam=None)
        self.assertEqual(response.status_code, 200, response.content)
        game = _fresh(self.game)
        self.assertIsNone(game.dire_team_id)
        self.assertIsNone(game.active_lineup_id)
        self.assertEqual(game.lineup_version, 1)
        self.assertEqual(game.historical_lineup_status, LineupStatus.LIVE_PREVIEW)
        self.assertEqual(GameLineupRevision.objects.count(), 1)

    def test_bracket_save_completed_bye_over_pinned_game_marks_no_lineup(self) -> None:
        self.place_in_bracket()
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        response = self.save_bracket(
            direTeam=None, status="completed", winner="radiant"
        )
        self.assertEqual(response.status_code, 200, response.content)
        game = _fresh(self.game)
        self.assertIsNone(game.active_lineup_id)
        self.assertEqual(game.historical_lineup_status, LineupStatus.NO_COMPLETE_LINEUP)
        self.assertEqual(GameLineupRevision.objects.count(), 1)

    def assert_single_pin(self, game: Game, kind: str) -> None:
        game = _fresh(game)
        self.assertEqual(game.historical_lineup_status, LineupStatus.LOCKED)
        self.assertEqual(game.active_lineup.kind, kind)
        self.assertEqual(game.lineup_version, 1)
        self.assertEqual(
            GameLineupRevision.objects.filter(game_identity_id=game.pk).count(), 1
        )

    def test_inserted_live_game_pins_automatic_start(self) -> None:
        game = self.fx.game(status="live", position=3)
        self.assertEqual(_fresh(game).status, "live")
        self.assert_single_pin(game, LineupKind.AUTOMATIC_START)

    def test_inserted_completed_game_pins_unplayed_result(self) -> None:
        game = self.fx.game(
            status="completed", position=3, winning_team=self.fx.teams[0]
        )
        self.assertEqual(_fresh(game).status, "completed")
        self.assert_single_pin(game, LineupKind.UNPLAYED_RESULT)

    def test_inserted_started_bye_marks_no_complete_lineup(self) -> None:
        game = self.fx.game(status="live", position=3, dire_team=None)
        game = _fresh(game)
        self.assertEqual(game.historical_lineup_status, LineupStatus.NO_COMPLETE_LINEUP)
        self.assertIsNone(game.active_lineup_id)
        self.assertFalse(GameLineupRevision.objects.exists())

    def test_inserted_started_unknown_game_stays_unknown(self) -> None:
        game = self.fx.game(
            status="completed",
            position=3,
            winning_team=self.fx.teams[0],
            historical_lineup_status=LineupStatus.UNKNOWN_PRE_ROLLOUT,
        )
        game = _fresh(game)
        self.assertEqual(
            game.historical_lineup_status, LineupStatus.UNKNOWN_PRE_ROLLOUT
        )
        self.assertIsNone(game.active_lineup_id)
        self.assertFalse(GameLineupRevision.objects.exists())

    def test_bracket_save_new_completed_match_pins_unplayed_result(self) -> None:
        response = self.client.post(
            f"/api/bracket/tournaments/{self.fx.tournament.pk}/save/",
            {
                "matches": [
                    {
                        "id": "w-2-0",
                        "round": 2,
                        "position": 0,
                        "bracketType": "winners",
                        "radiantTeam": {"pk": self.fx.teams[0].pk},
                        "direTeam": {"pk": self.fx.teams[1].pk},
                        "status": "completed",
                        "winner": "radiant",
                    }
                ]
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        game = Game.objects.nocache().get(
            tournament=self.fx.tournament, bracket_type="winners", round=2, position=0
        )
        self.assertNotEqual(game.pk, self.game.pk)
        self.assertEqual(game.status, "completed")
        self.assertEqual(game.winning_team_id, self.fx.teams[0].pk)
        self.assert_single_pin(game, LineupKind.UNPLAYED_RESULT)

    def test_side_clear_on_pinned_game_requires_correction(self) -> None:
        lock_game_lineup(self.game.pk, expected_version=0, actor_id=self.fx.staff.pk)
        with self.assertRaises(LineupError) as caught:
            Game.objects.filter(pk=self.game.pk).update(dire_team=None)
        self.assertEqual(caught.exception.code, "lineup_correction_required")
        self.assertEqual(_fresh(self.game).dire_team_id, self.fx.teams[1].pk)

    def test_side_clear_on_pending_unpinned_game_is_allowed(self) -> None:
        Game.objects.filter(pk=self.game.pk).update(dire_team=None)
        game = _fresh(self.game)
        self.assertIsNone(game.dire_team_id)
        self.assertEqual(game.historical_lineup_status, LineupStatus.LIVE_PREVIEW)

    def test_team_deletion_detaches_pinned_side_and_keeps_identity(self) -> None:
        revision = lock_game_lineup(
            self.game.pk, expected_version=0, actor_id=self.fx.staff.pk
        )
        dire_pk = self.fx.teams[1].pk
        self.fx.teams[1].delete()
        game = _fresh(self.game)
        self.assertIsNone(game.dire_team_id)
        self.assertEqual(game.dire_team_identity_id, dire_pk)
        self.assertEqual(game.active_lineup_id, revision.pk)

    def test_positional_save_arguments_are_rejected(self) -> None:
        with self.assertRaises(TypeError):
            self.game.save(False, False)

    def test_bye_completion_marks_no_complete_lineup(self) -> None:
        bye = self.fx.game(dire_team=None, position=1)
        bye.winning_team = self.fx.teams[0]
        bye.status = "completed"
        bye.save()
        bye = _fresh(bye)
        self.assertIsNone(bye.active_lineup_id)
        self.assertEqual(bye.historical_lineup_status, LineupStatus.NO_COMPLETE_LINEUP)
        self.assertFalse(GameLineupRevision.objects.exists())

    def test_unknown_pre_rollout_game_never_auto_locks(self) -> None:
        legacy = self.fx.game(
            status="live",
            position=2,
            historical_lineup_status=LineupStatus.UNKNOWN_PRE_ROLLOUT,
        )
        legacy.status = "completed"
        legacy.winning_team = self.fx.teams[0]
        legacy.save()
        legacy = _fresh(legacy)
        self.assertEqual(
            legacy.historical_lineup_status, LineupStatus.UNKNOWN_PRE_ROLLOUT
        )
        self.assertIsNone(legacy.active_lineup_id)
        with self.assertRaises(LineupError) as caught:
            lock_game_lineup(legacy.pk, expected_version=0, actor_id=self.fx.staff.pk)
        self.assertEqual(caught.exception.code, "lineup_correction_required")
        revision = correct_game_lineup(
            legacy.pk,
            expected_version=0,
            actor_id=self.fx.staff.pk,
            reason="Record current lineup now",
        )
        self.assertEqual(revision.kind, LineupKind.CORRECTION)
        self.assertEqual(_fresh(legacy).historical_lineup_status, LineupStatus.LOCKED)

    def test_lock_emits_one_bracket_update_after_commit(self) -> None:
        with mock.patch("tournament.broadcast.send") as send:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                lock_game_lineup(
                    self.game.pk, expected_version=0, actor_id=self.fx.staff.pk
                )
            bracket_messages = [
                call
                for call in send.call_args_list
                if call.args[1].get("type") == "bracket.update"
            ]
        self.assertEqual(len(bracket_messages), 1)
        self.assertEqual(bracket_messages[0].args[1]["game_id"], self.game.pk)
        self.assertTrue(callbacks)

    def test_failed_lock_emits_nothing(self) -> None:
        with mock.patch("tournament.broadcast.send") as send:
            with self.captureOnCommitCallbacks(execute=True):
                with self.assertRaises(LineupError):
                    lock_game_lineup(
                        self.game.pk, expected_version=7, actor_id=self.fx.staff.pk
                    )
        self.assertFalse(
            [
                c
                for c in send.call_args_list
                if c.args[1].get("type") == "bracket.update"
            ]
        )


@override_settings(CACHEOPS_ENABLED=False)
class DownstreamLineupUnwindTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("gdu")
        self.later = self.fx.game(
            radiant_team=None,
            dire_team=self.fx.teams[2],
            bracket_type="winners",
            round=2,
            position=0,
        )
        self.upstream = self.fx.game(
            bracket_type="winners",
            round=1,
            position=0,
            next_game=self.later,
            next_game_slot="radiant",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.fx.staff)
        self.url = f"/api/bracket/games/{self.upstream.pk}/advance-winner/"

    def advance(self, winner: str | None) -> object:
        return self.client.post(self.url, {"winner": winner}, format="json")

    def lock_later(self) -> GameLineupRevision:
        response = self.advance("radiant")
        self.assertEqual(response.status_code, 200, response.content)
        return lock_game_lineup(
            self.later.pk,
            expected_version=_fresh(self.later).lineup_version,
            actor_id=self.fx.staff.pk,
        )

    def test_unset_releases_downstream_explicit_lock(self) -> None:
        first = self.lock_later()
        response = self.advance(None)
        self.assertEqual(response.status_code, 200, response.content)
        later = _fresh(self.later)
        self.assertIsNone(later.radiant_team_id)
        self.assertIsNone(later.active_lineup_id)
        self.assertEqual(later.historical_lineup_status, LineupStatus.LIVE_PREVIEW)
        self.assertEqual(later.lineup_version, 1)
        self.assertTrue(GameLineupRevision.objects.filter(pk=first.pk).exists())
        self.assertEqual(_fresh(self.upstream).status, "pending")

        second = self.lock_later()
        self.assertEqual(second.version, 2)
        self.assertEqual(second.previous_id, first.pk)

    def test_changed_winner_releases_downstream_lock(self) -> None:
        self.lock_later()
        response = self.advance("dire")
        self.assertEqual(response.status_code, 200, response.content)
        later = _fresh(self.later)
        self.assertEqual(later.radiant_team_id, self.fx.teams[1].pk)
        self.assertIsNone(later.active_lineup_id)

    def test_unset_blocked_while_downstream_live(self) -> None:
        pinned = self.lock_later()
        later = _fresh(self.later)
        later.status = "live"
        later.save()
        response = self.advance(None)
        self.assertEqual(response.status_code, 409, response.content)
        body = response.json()
        self.assertEqual(body["code"], "downstream_match_live")
        self.assertEqual(body["details"]["downstream_game_id"], self.later.pk)
        later = _fresh(self.later)
        self.assertEqual(later.radiant_team_id, self.fx.teams[0].pk)
        self.assertEqual(later.active_lineup_id, pinned.pk)
        self.assertEqual(_fresh(self.upstream).status, "completed")

    def test_changed_winner_blocked_while_downstream_live(self) -> None:
        self.lock_later()
        later = _fresh(self.later)
        later.status = "live"
        later.save()
        response = self.advance("dire")
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["code"], "downstream_match_live")
        upstream = _fresh(self.upstream)
        self.assertEqual(upstream.winning_team_id, self.fx.teams[0].pk)
        self.assertEqual(_fresh(self.later).radiant_team_id, self.fx.teams[0].pk)

    def test_unset_after_downstream_returns_to_pending_releases_start_pin(
        self,
    ) -> None:
        self.advance("radiant")
        later = _fresh(self.later)
        later.status = "live"
        later.save()
        later = _fresh(later)
        self.assertEqual(later.active_lineup.kind, LineupKind.AUTOMATIC_START)
        later.status = "pending"
        later.save()
        response = self.advance(None)
        self.assertEqual(response.status_code, 200, response.content)
        later = _fresh(self.later)
        self.assertIsNone(later.radiant_team_id)
        self.assertIsNone(later.active_lineup_id)


@override_settings(CACHEOPS_ENABLED=False)
class GameLineupCorrectionTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("glc")
        self.game = self.fx.game()
        self.v1 = lock_game_lineup(
            self.game.pk, expected_version=0, actor_id=self.fx.staff.pk
        )

    def correct(self, **kwargs: object) -> GameLineupRevision:
        values: dict[str, object] = {
            "expected_version": 1,
            "actor_id": self.fx.staff.pk,
            "reason": "Wrong roster recorded",
        }
        values.update(kwargs)
        return correct_game_lineup(self.game.pk, **values)

    def test_correction_requires_reason(self) -> None:
        with self.assertRaises(LineupError) as caught:
            self.correct(reason="  ")
        self.assertEqual(caught.exception.code, "lineup_reason_required")

    def test_same_pair_recapture_appends_and_keeps_v1(self) -> None:
        v1_payload = dict(self.v1.radiant_state.payload)
        self.fx.teams[0].members.remove(self.fx.members[0])
        v2 = self.correct()
        self.assertEqual(v2.version, 2)
        self.assertEqual(v2.previous_id, self.v1.pk)
        self.assertEqual(v2.kind, LineupKind.CORRECTION)
        self.assertEqual(v2.reason, "Wrong roster recorded")
        self.assertNotEqual(v2.radiant_state_id, self.v1.radiant_state_id)
        self.v1.refresh_from_db()
        self.assertEqual(self.v1.radiant_state.payload, v1_payload)
        game = _fresh(self.game)
        self.assertEqual((game.active_lineup_id, game.lineup_version), (v2.pk, 2))

    def test_pair_correction_moves_live_sides(self) -> None:
        v2 = self.correct(dire_team_id=self.fx.teams[2].pk)
        self.assertEqual(v2.dire_team_identity_id, self.fx.teams[2].pk)
        game = _fresh(self.game)
        self.assertEqual(game.dire_team_id, self.fx.teams[2].pk)
        self.assertEqual(game.dire_team_identity_id, self.fx.teams[2].pk)
        self.assertEqual(self.v1.dire_team_identity_id, self.fx.teams[1].pk)

    def test_correction_version_conflict_leaves_everything(self) -> None:
        with self.assertRaises(LineupError) as caught:
            self.correct(expected_version=0)
        self.assertEqual(caught.exception.code, "stale_lineup_version")
        self.assertEqual(GameLineupRevision.objects.count(), 1)

    def test_correction_rejects_foreign_team(self) -> None:
        other = LineupFixture("glc-other")
        with self.assertRaises(LineupError) as caught:
            self.correct(dire_team_id=other.teams[0].pk)
        self.assertEqual(caught.exception.code, "team_not_in_tournament")
        self.assertEqual(_fresh(self.game).dire_team_id, self.fx.teams[1].pk)

    def test_pair_correction_with_result_requires_unset(self) -> None:
        game = _fresh(self.game)
        game.winning_team = self.fx.teams[0]
        game.status = "completed"
        game.save()
        with self.assertRaises(LineupError) as caught:
            self.correct(dire_team_id=self.fx.teams[2].pk)
        self.assertEqual(caught.exception.code, "lineup_result_must_be_unset")
