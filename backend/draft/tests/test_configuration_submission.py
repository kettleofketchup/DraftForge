import json
from datetime import date, timedelta
from typing import Any
from unittest.mock import patch

from django.db import connection
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.catalogs.registry import get_registry
from draft.catalogs.schemas import PresetSelection
from draft.catalogs.validation import ConfigurationError
from draft.models import DraftTeam, HeroDraft, HeroDraftEvent, HeroDraftRound
from draft.services.configuration.creation import create_draft_for_game
from draft.services.configuration.errors import SubmissionError
from draft.services.configuration.registry import (
    RegistrySubject,
    bind_fixture_subject,
    unbind_fixture_subject,
)
from draft.services.hero import auto_random_pick, build_draft_rounds, submit_pick
from tournament.models import Game, Team, Tournament
from tournament.models.team_log import TeamLogVia
from tournament.services.team_management import set_captain


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class ConfigurationSubmissionTests(TestCase):
    def setUp(self) -> None:
        self.owner = Tournament.objects.create(
            name="Submission", date_played=date.today()
        )
        self.captains = [
            CustomUser.objects.create_user(username=f"submit{i}") for i in range(3)
        ]
        self.teams = [
            Team.objects.create(tournament=self.owner, name=f"Submit{i}", captain=cap)
            for i, cap in enumerate(self.captains[:2])
        ]
        self.game = Game.objects.create(
            tournament=self.owner, radiant_team=self.teams[0], dire_team=self.teams[1]
        )

    def make_draft(self, key: str | None = None) -> HeroDraft:
        if key:
            self.owner.game_type = 2
            self.owner.people_per_team = 6
            self.owner.save()
            options = self.owner.get_draft_options(fresh=True)
            options.hero_draft_config = {
                "schema_version": 1,
                "preset_key": key,
                "preset_version": "1",
            }
            options.save()
            if key.startswith("synthetic-"):
                subject = RegistrySubject(kind="game", pk=self.game.pk)
                bind_fixture_subject(subject, "synthetic-v1")
                self.addCleanup(unbind_fixture_subject, subject)
        return create_draft_for_game(self.game.pk)

    def choose(self, draft: HeroDraft) -> None:
        first = draft.draft_teams.order_by("pk").first()
        draft.state = "choosing"
        draft.roll_winner = first
        draft.save(update_fields=["state", "roll_winner"])
        for cap, body in (
            (self.captains[0], {"choice_type": "pick_order", "value": "first"}),
            (self.captains[1], {"choice_type": "side", "value": "radiant"}),
        ):
            response = self.post(draft, cap, "submit-choice", body)
            self.assertEqual(response.status_code, 200, response.data)

    def new_game(self) -> None:
        self.game = Game.objects.create(
            tournament=self.owner,
            radiant_team=self.teams[0],
            dire_team=self.teams[1],
        )

    def start(self, draft: HeroDraft) -> tuple[DraftTeam, DraftTeam]:
        first, second = draft.draft_teams.order_by("pk")
        first.is_first_pick = True
        first.save()
        second.is_first_pick = False
        second.save()
        build_draft_rounds(draft, first, second)
        draft.state = "drafting"
        draft.save(update_fields=["state"])
        rnd = draft.rounds.first()
        rnd.state = "active"
        rnd.started_at = timezone.now() - timedelta(seconds=40)
        rnd.save()
        return first, second

    def state(self, draft: HeroDraft) -> dict[str, Any]:
        return {
            "draft": HeroDraft.objects.nocache().filter(pk=draft.pk).values().get(),
            "teams": list(
                DraftTeam.objects.nocache().filter(draft=draft).order_by("pk").values()
            ),
            "rounds": list(
                HeroDraftRound.objects.nocache()
                .filter(draft=draft)
                .order_by("pk")
                .values()
            ),
            "events": list(
                HeroDraftEvent.objects.nocache()
                .filter(draft=draft)
                .order_by("pk")
                .values()
            ),
        }

    def raw_snapshot(self, draft: HeroDraft, snapshot: object) -> None:
        with connection.cursor() as cursor:
            table = connection.ops.quote_name(HeroDraft._meta.db_table)
            cursor.execute(
                f"UPDATE {table} SET draft_config = %s WHERE id = %s",
                [json.dumps(snapshot), draft.pk],
            )

    def post(
        self, draft: HeroDraft, user: CustomUser, action: str, body: dict[str, Any]
    ) -> Response:
        client = APIClient()
        client.force_authenticate(user)
        return client.post(f"/api/herodraft/{draft.pk}/{action}/", body, format="json")

    def test_service_rejects_non_strict_and_outside_pool_ids_without_writes(
        self,
    ) -> None:
        draft = self.make_draft()
        team, _ = self.start(draft)
        before = self.state(draft)
        for hero_id in (True, 1.0, "1", 1.5, 0, -1, 32768, 999):
            with self.subTest(hero_id=hero_id):
                with self.assertRaises(ValueError):
                    submit_pick(draft, team, hero_id, actor_user_id=self.captains[0].pk)
                self.assertEqual(self.state(draft), before)

    def test_http_rejects_coercible_ids_and_actor_injection_without_writes(
        self,
    ) -> None:
        draft = self.make_draft()
        self.start(draft)
        before = self.state(draft)
        for body in (
            {"hero_id": True},
            {"hero_id": 1.0},
            {"hero_id": "1"},
            {"hero_id": 1.5},
            {"hero_id": 1, "system_actor": True},
            {"hero_id": 1, "actor_user_id": self.captains[0].pk},
        ):
            with self.subTest(body=body):
                response = self.post(draft, self.captains[0], "submit-pick", body)
                self.assertEqual(response.status_code, 400, response.data)
                self.assertEqual(self.state(draft), before)

    def test_inactive_and_corrupt_drafts_reject_before_timing(self) -> None:
        draft = self.make_draft()
        team, _ = self.start(draft)
        for state in ("paused", "waiting_for_captains", "completed"):
            draft.state = state
            draft.save(update_fields=["state"])
            before = self.state(draft)
            with self.assertRaises(ValueError):
                submit_pick(draft, team, 1, actor_user_id=self.captains[0].pk)
            self.assertEqual(self.state(draft), before)
        draft.state = "drafting"
        draft.save(update_fields=["state"])
        self.raw_snapshot(draft, {})
        before = self.state(draft)
        with self.assertRaises(ConfigurationError):
            submit_pick(draft, team, 1, actor_user_id=self.captains[0].pk)
        self.assertEqual(self.state(draft), before)

    def test_foreign_team_wrong_turn_missing_round_and_used_hero_do_not_write(
        self,
    ) -> None:
        draft = self.make_draft()
        team, other = self.start(draft)
        foreign = DraftTeam.objects.create(
            draft=self.make_other_draft(), tournament_team=self.teams[0]
        )
        for candidate in (foreign, other):
            before = self.state(draft)
            with self.assertRaises(ValueError):
                submit_pick(draft, candidate, 1, actor_user_id=candidate.captain.pk)
            self.assertEqual(self.state(draft), before)
        submit_pick(draft, team, 1, actor_user_id=self.captains[0].pk)
        active = draft.rounds.get(state="active")
        before = self.state(draft)
        with self.assertRaises(ValueError):
            submit_pick(
                draft, active.draft_team, 1, actor_user_id=active.draft_team.captain.pk
            )
        self.assertEqual(self.state(draft), before)
        active.state = "planned"
        active.save()
        before = self.state(draft)
        with self.assertRaises(ValueError):
            submit_pick(
                draft, active.draft_team, 2, actor_user_id=active.draft_team.captain.pk
            )
        self.assertEqual(self.state(draft), before)

    def make_other_draft(self) -> HeroDraft:
        return HeroDraft.objects.create(game=Game.objects.create())

    def test_replaced_captain_between_view_lookup_and_lock_is_denied(self) -> None:
        draft = self.make_draft()
        self.start(draft)
        original = submit_pick

        self.teams[0].members.add(self.captains[2])

        def replace_then_submit(*args: Any, **kwargs: Any) -> HeroDraftRound:
            set_captain(
                self.teams[0], self.captains[2], actor=None, via=TeamLogVia.SYSTEM
            )
            return original(*args, **kwargs)

        before_rounds = self.state(draft)["rounds"]
        with patch("draft.views.hero.submit_pick", side_effect=replace_then_submit):
            response = self.post(draft, self.captains[0], "submit-pick", {"hero_id": 1})
        self.assertEqual(response.status_code, 403, response.data)
        self.assertEqual(self.state(draft)["rounds"], before_rounds)
        self.assertFalse(draft.events.filter(event_type="hero_selected").exists())
        response = self.post(draft, self.captains[2], "submit-pick", {"hero_id": 1})
        self.assertEqual(response.status_code, 200, response.data)

    def test_system_actor_is_explicit_and_cannot_impersonate_user(self) -> None:
        draft = self.make_draft()
        team, _ = self.start(draft)
        before = self.state(draft)
        for actor, system in (
            (None, False),
            (self.captains[2].pk, False),
            (self.captains[0].pk, True),
        ):
            with self.assertRaises(ValueError):
                submit_pick(draft, team, 1, actor_user_id=actor, system_actor=system)
            self.assertEqual(self.state(draft), before)
        completed = auto_random_pick(draft, team)
        self.assertEqual(completed.state, "completed")
        self.assertEqual(draft.events.filter(event_type="round_timeout").count(), 1)

    def test_malformed_active_round_is_rejected_without_writes(self) -> None:
        draft = self.make_draft()
        team, _ = self.start(draft)
        active = draft.rounds.get(state="active")
        for fields in (
            {"started_at": None},
            {"round_number": 129},
            {"action_type": "pick"},
        ):
            with self.subTest(fields=fields):
                original = {key: getattr(active, key) for key in fields}
                HeroDraftRound.objects.filter(pk=active.pk).update(**fields)
                try:
                    before = self.state(draft)
                    with self.assertRaises(ValueError):
                        submit_pick(draft, team, 1, actor_user_id=team.captain.pk)
                    self.assertEqual(self.state(draft), before)
                finally:
                    HeroDraftRound.objects.filter(pk=active.pk).update(**original)

    def test_actor_ids_cannot_use_boolean_or_truthy_system_flags(self) -> None:
        draft = self.make_draft()
        team, _ = self.start(draft)
        before = self.state(draft)
        for actor, system in ((True, False), (None, 1)):
            with self.assertRaises(ValueError):
                submit_pick(draft, team, 1, actor_user_id=actor, system_actor=system)
            self.assertEqual(self.state(draft), before)

    def test_spectator_is_denied(self) -> None:
        draft = self.make_draft()
        self.start(draft)
        before = self.state(draft)
        response = self.post(draft, self.captains[2], "submit-pick", {"hero_id": 1})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.state(draft), before)

    @patch("draft.views.hero.hero_tick.start_tick_broadcaster")
    def test_fresh_requests_complete_both_synthetic_sequences(self, _tick: Any) -> None:
        for key, count in (
            ("synthetic-deadlock-16", 16),
            ("synthetic-deadlock-18", 18),
        ):
            with self.subTest(key=key):
                if HeroDraft.objects.filter(game=self.game).exists():
                    self.game = Game.objects.create(
                        tournament=self.owner,
                        radiant_team=self.teams[0],
                        dire_team=self.teams[1],
                    )
                draft = self.make_draft(key)
                first = draft.draft_teams.order_by("pk").first()
                draft.state = "choosing"
                draft.roll_winner = first
                draft.save(update_fields=["state", "roll_winner"])
                for cap, body in (
                    (self.captains[0], {"choice_type": "pick_order", "value": "first"}),
                    (self.captains[1], {"choice_type": "side", "value": "radiant"}),
                ):
                    response = self.post(draft, cap, "submit-choice", body)
                    self.assertEqual(response.status_code, 200, response.data)
                active = draft.rounds.get(state="active")
                before = self.state(draft)
                response = self.post(
                    draft, active.draft_team.captain, "submit-pick", {"hero_id": 40}
                )
                self.assertEqual(response.status_code, 400, response.data)
                with self.assertRaises(SubmissionError) as raised:
                    submit_pick(
                        draft,
                        active.draft_team,
                        40,
                        actor_user_id=active.draft_team.captain.pk,
                    )
                self.assertEqual(raised.exception.code, "hero_not_eligible")
                self.assertEqual(self.state(draft), before)
                for hero_id in range(1, count + 1):
                    active = draft.rounds.get(state="active")
                    response = self.post(
                        draft,
                        active.draft_team.captain,
                        "submit-pick",
                        {"hero_id": hero_id},
                    )
                    self.assertEqual(response.status_code, 200, response.data)
                draft.refresh_from_db()
                self.assertEqual(draft.state, "completed")
                self.assertEqual(draft.rounds.filter(state="completed").count(), count)
                self.assertEqual(draft.rounds.get(round_number=1).hero_id, 1)

    def test_choice_on_copied_unbound_snapshot_is_rejected_without_writes(self) -> None:
        bound = self.make_draft("synthetic-deadlock-16")
        copied = self.make_other_draft()
        self.raw_snapshot(copied, bound.draft_config)
        for tournament_team in self.teams:
            DraftTeam.objects.create(draft=copied, tournament_team=tournament_team)
        team = copied.draft_teams.first()
        copied.state = "choosing"
        copied.roll_winner = team
        copied.save(update_fields=["state", "roll_winner"])
        before = self.state(copied)
        response = self.post(
            copied,
            team.captain,
            "submit-choice",
            {"choice_type": "pick_order", "value": "first"},
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(self.state(copied), before)

    def test_copied_unbound_synthetic_snapshot_is_rejected_without_writes(self) -> None:
        bound = self.make_draft("synthetic-deadlock-16")
        copied = self.make_other_draft()
        self.raw_snapshot(copied, bound.draft_config)
        for tournament_team in self.teams:
            DraftTeam.objects.create(draft=copied, tournament_team=tournament_team)
        copied.state = "drafting"
        copied.save(update_fields=["state"])
        team = copied.draft_teams.first()
        HeroDraftRound.objects.create(
            draft=copied,
            draft_team=team,
            round_number=1,
            action_type="ban",
            state="active",
            started_at=timezone.now(),
        )
        before = self.state(copied)
        response = self.post(copied, team.captain, "submit-pick", {"hero_id": 1})
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(self.state(copied), before)
        with patch("draft.views.hero.get_available_heroes", return_value=[1]):
            response = self.post(copied, team.captain, "submit-pick", {"hero_id": 1})
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data["code"], "unknown_configuration")
        self.assertEqual(self.state(copied), before)

    @patch("draft.views.hero.hero_tick.start_tick_broadcaster")
    def test_full_deadlock_pick_ban_run_completes(self, _tick: Any) -> None:
        for key, count in (("deadlock-16", 16), ("deadlock-18", 18)):
            with self.subTest(key=key):
                if HeroDraft.objects.filter(game=self.game).exists():
                    self.new_game()
                draft = self.make_draft(key)
                self.assertEqual(draft.draft_config["catalog_key"], "deadlock")
                pool = (
                    get_registry()
                    .resolve(PresetSelection(preset_key=key, preset_version="1"))
                    .eligible_hero_ids
                )
                self.choose(draft)
                for hero_id in pool[:count]:
                    active = draft.rounds.get(state="active")
                    response = self.post(
                        draft,
                        active.draft_team.captain,
                        "submit-pick",
                        {"hero_id": hero_id},
                    )
                    self.assertEqual(response.status_code, 200, response.data)
                draft.refresh_from_db()
                self.assertEqual(draft.state, "completed")
                rounds = draft.rounds.order_by("round_number")
                self.assertEqual([r.hero_id for r in rounds], list(pool[:count]))
                self.assertEqual(rounds.filter(action_type="pick").count(), 12)

    @patch("draft.views.hero.hero_tick.start_tick_broadcaster")
    def test_rejects_ineligible_and_in_development_hero_ids(self, _tick: Any) -> None:
        draft = self.make_draft("deadlock-16")
        self.choose(draft)
        active = draft.rounds.get(state="active")
        before = self.state(draft)
        for hero_id in (86, 88, 5, 999):
            with self.subTest(hero_id=hero_id):
                response = self.post(
                    draft,
                    active.draft_team.captain,
                    "submit-pick",
                    {"hero_id": hero_id},
                )
                self.assertEqual(response.status_code, 400, response.data)
                with self.assertRaises(SubmissionError) as raised:
                    submit_pick(
                        draft,
                        active.draft_team,
                        hero_id,
                        actor_user_id=active.draft_team.captain.pk,
                    )
                self.assertEqual(raised.exception.code, "hero_not_eligible")
                self.assertEqual(self.state(draft), before)
