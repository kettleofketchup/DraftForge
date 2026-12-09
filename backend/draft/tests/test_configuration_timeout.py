import json
import threading
from datetime import date, timedelta
from typing import Any
from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.db import OperationalError, connection
from django.db.models import QuerySet
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from structlog.testing import capture_logs

from app.models import CustomUser
from draft.models import DraftTeam, HeroDraft, HeroDraftEvent, HeroDraftRound
from draft.services.configuration.creation import create_draft_for_game
from draft.services.configuration.errors import SubmissionError
from draft.services.configuration.registry import (
    RegistrySubject,
    bind_fixture_subject,
    unbind_fixture_subject,
)
from draft.services.configuration.reset import reset_for_staff
from draft.services.hero import build_draft_rounds
from draft.tasks import draft_tick, hero_tick
from draft.tasks.draft_tick import get_redis_client, lock_key
from tournament.models import Game, Team, Tournament

DEFECT = "timeout_configuration_defect"


class RecordingLayer:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.picked = threading.Event()

    async def group_send(self, group: str, message: dict[str, Any]) -> None:
        self.sent.append((group, message))
        if message.get("event_type") == "hero_selected":
            self.picked.set()


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class TimeoutConfigurationTests(TransactionTestCase):
    def setUp(self) -> None:
        self.tournament = Tournament.objects.create(
            name="Timeout Config", date_played=date.today()
        )
        caps = [CustomUser.objects.create_user(username=f"tc{i}") for i in range(2)]
        teams = [
            Team.objects.create(tournament=self.tournament, name=f"TC{i}", captain=c)
            for i, c in enumerate(caps)
        ]
        self.game = Game.objects.create(
            tournament=self.tournament, radiant_team=teams[0], dire_team=teams[1]
        )
        draft_tick.stop_all_broadcasters()
        self.addCleanup(draft_tick.stop_all_broadcasters)

    def make(self, *, synthetic: bool = False) -> HeroDraft:
        if synthetic:
            self.tournament.game_type = 2
            self.tournament.people_per_team = 6
            self.tournament.save()
            options = self.tournament.get_draft_options(fresh=True)
            options.hero_draft_config = {
                "schema_version": 1,
                "preset_key": "synthetic-deadlock-16",
                "preset_version": "1",
            }
            options.save()
            subject = RegistrySubject(kind="game", pk=self.game.pk)
            bind_fixture_subject(subject, "synthetic-v1")
            self.addCleanup(unbind_fixture_subject, subject)
        draft = create_draft_for_game(self.game.pk)
        self.arm(draft)
        r = get_redis_client()
        self.addCleanup(r.delete, hero_tick.timeout_defect_key(draft.pk))
        self.addCleanup(r.delete, hero_tick.conn_count_key(draft.pk))
        self.addCleanup(r.delete, lock_key("herodraft", draft.pk))
        return HeroDraft.objects.nocache().get(pk=draft.pk)

    def arm(self, draft: HeroDraft) -> None:
        first, second = draft.draft_teams.order_by("pk")
        DraftTeam.objects.filter(pk=first.pk).update(is_first_pick=True)
        DraftTeam.objects.filter(pk=second.pk).update(is_first_pick=False)
        first.refresh_from_db()
        second.refresh_from_db()
        build_draft_rounds(draft, first, second)
        HeroDraft.objects.filter(pk=draft.pk).update(state="drafting")
        rnd = draft.rounds.order_by("round_number").first()
        rnd.state = "active"
        rnd.started_at = timezone.now() - timedelta(hours=1)
        rnd.save()

    def corrupt(self, draft: HeroDraft, snapshot: object) -> None:
        with connection.cursor() as cursor:
            table = connection.ops.quote_name(HeroDraft._meta.db_table)
            cursor.execute(
                f"UPDATE {table} SET draft_config = %s WHERE id = %s",
                [json.dumps(snapshot), draft.pk],
            )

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

    def driver_timeout(self, draft: HeroDraft) -> str | None:
        return async_to_sync(hero_tick.HERO_TICK_DRIVER.check_timeout)(draft.pk)

    def defects(self, logs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [e for e in logs if e["event"] == DEFECT]

    def run_loop(self, draft: HeroDraft, layer: RecordingLayer) -> list[dict[str, Any]]:
        hero_tick.increment_connection_count(draft.pk, "tc-chan")
        with (
            capture_logs() as logs,
            patch("draft.tasks.hero_tick.get_channel_layer", return_value=layer),
            patch(
                "draft.services.hero_broadcast.get_channel_layer", return_value=layer
            ),
        ):
            self.assertTrue(hero_tick.start_tick_broadcaster(draft.pk))
            info = hero_tick._active_tick_tasks.get(draft.pk)
            if info is not None:
                info.thread.join(timeout=10)
                self.assertFalse(info.thread.is_alive())
        return logs

    def test_corrupt_snapshot_stops_once_without_mutation(self) -> None:
        draft = self.make()
        self.corrupt(draft, {"schema_version": 1, "game_type": 9})
        before = self.state(draft)
        with capture_logs() as logs:
            self.assertEqual(self.driver_timeout(draft), "configuration_defect")
            self.assertEqual(self.driver_timeout(draft), "configuration_defect")
        self.assertEqual(self.state(draft), before)
        defects = self.defects(logs)
        self.assertEqual(len(defects), 1)
        self.assertEqual(defects[0]["system"], "herodraft")
        self.assertEqual(defects[0]["subsystem"], "timer")
        self.assertEqual(defects[0]["draft_id"], draft.pk)
        self.assertEqual(defects[0]["configuration_revision"], 1)
        self.assertEqual(
            hero_tick.should_continue_ticking(draft.pk, get_redis_client()),
            (False, "configuration_defect"),
        )

    def test_no_available_hero_is_a_typed_defect_not_dota_fallback(self) -> None:
        draft = self.make()
        before = self.state(draft)
        with (
            patch("draft.services.hero.get_available_heroes", return_value=[]),
            capture_logs() as logs,
        ):
            self.assertEqual(self.driver_timeout(draft), "configuration_defect")
        self.assertEqual(self.state(draft), before)
        self.assertEqual(self.defects(logs)[0]["code"], "no_available_heroes")

    def test_submission_failure_rolls_back_timeout_audit(self) -> None:
        draft = self.make()
        before = self.state(draft)
        with patch(
            "draft.services.hero.submit_pick",
            side_effect=SubmissionError("hero_not_eligible", "nope"),
        ):
            self.assertEqual(self.driver_timeout(draft), "configuration_defect")
        self.assertEqual(self.state(draft), before)
        self.assertFalse(
            HeroDraftEvent.objects.filter(
                draft=draft, event_type="round_timeout"
            ).exists()
        )

    def test_timeout_locks_draft_then_team_then_round(self) -> None:
        draft = self.make()
        locked: list[type] = []
        original = QuerySet.select_for_update

        def record(qs: QuerySet, *args: Any, **kwargs: Any) -> QuerySet:
            locked.append(qs.model)
            return original(qs, *args, **kwargs)

        with patch.object(QuerySet, "select_for_update", autospec=True) as sfu:
            sfu.side_effect = record
            self.driver_timeout(draft)
        self.assertEqual(locked[:3], [HeroDraft, DraftTeam, HeroDraftRound])

    def test_database_errors_are_not_configuration_defects(self) -> None:
        draft = self.make()
        before = self.state(draft)
        with (
            patch(
                "draft.services.hero.submit_pick", side_effect=OperationalError("db")
            ),
            self.assertRaises(OperationalError),
        ):
            self.driver_timeout(draft)
        self.assertEqual(self.state(draft), before)
        self.assertIsNone(
            get_redis_client().get(hero_tick.timeout_defect_key(draft.pk))
        )

    def test_programming_errors_are_not_swallowed(self) -> None:
        draft = self.make()
        before = self.state(draft)
        with (
            patch("draft.services.hero.submit_pick", side_effect=RuntimeError("bug")),
            self.assertRaises(RuntimeError),
        ):
            self.driver_timeout(draft)
        self.assertEqual(self.state(draft), before)
        self.assertIsNone(
            get_redis_client().get(hero_tick.timeout_defect_key(draft.pk))
        )

    def test_module_check_timeout_keeps_returning_none_on_defect(self) -> None:
        draft = self.make()
        self.corrupt(draft, {"schema_version": 1, "game_type": 9})
        self.assertIsNone(async_to_sync(hero_tick.check_timeout)(draft.pk))

    def test_real_loop_stops_cleanly_and_restarts_after_new_revision(self) -> None:
        draft = self.make()
        valid = HeroDraft.objects.nocache().get(pk=draft.pk).draft_config
        self.corrupt(draft, {"schema_version": 1, "game_type": 9})
        before = self.state(draft)
        layer = RecordingLayer()

        logs = self.run_loop(draft, layer)
        self.assertEqual(self.state(draft), before)
        self.assertEqual(len(self.defects(logs)), 1)
        stops = [e for e in logs if e["event"] == "tick_loop_stopping"]
        self.assertEqual([e["reason"] for e in stops], ["configuration_defect"])
        self.assertFalse([e for e in logs if e["event"] == "tick_broadcaster_error"])
        self.assertTrue(any(m["type"] == "herodraft.tick" for _, m in layer.sent))
        self.assertNotIn(draft.pk, hero_tick._active_tick_tasks)
        self.assertIsNone(get_redis_client().get(lock_key("herodraft", draft.pk)))

        logs = self.run_loop(draft, RecordingLayer())
        self.assertEqual(self.defects(logs), [])
        self.assertEqual(self.state(draft), before)

        self.corrupt(draft, valid)
        reset = reset_for_staff(draft.pk)
        self.assertEqual(reset.configuration_revision, 2)
        self.arm(reset)
        hero_tick.increment_connection_count(draft.pk, "tc-chan")
        recovered = RecordingLayer()
        with (
            patch("draft.tasks.hero_tick.get_channel_layer", return_value=recovered),
            patch(
                "draft.services.hero_broadcast.get_channel_layer",
                return_value=recovered,
            ),
        ):
            self.assertTrue(hero_tick.start_tick_broadcaster(draft.pk))
            self.wait_for_pick(draft, recovered)
            hero_tick.decrement_connection_count(draft.pk, "tc-chan")
            hero_tick.stop_tick_broadcaster(draft.pk)

    def wait_for_pick(self, draft: HeroDraft, layer: RecordingLayer) -> HeroDraftRound:
        self.assertTrue(
            layer.picked.wait(timeout=10), "timeout auto-pick did not happen"
        )
        return HeroDraftRound.objects.nocache().get(
            draft=draft, round_number=1, state="completed"
        )

    def test_bound_synthetic_timeout_through_real_tick_thread(self) -> None:
        draft = self.make(synthetic=True)
        layer = RecordingLayer()
        hero_tick.increment_connection_count(draft.pk, "tc-chan")
        with (
            patch("draft.tasks.hero_tick.get_channel_layer", return_value=layer),
            patch(
                "draft.services.hero_broadcast.get_channel_layer", return_value=layer
            ),
        ):
            self.assertTrue(hero_tick.start_tick_broadcaster(draft.pk))
            picked = self.wait_for_pick(draft, layer)
            hero_tick.decrement_connection_count(draft.pk, "tc-chan")
            hero_tick.stop_tick_broadcaster(draft.pk)
        self.assertIn(picked.hero_id, range(1, 33))
        self.assertTrue(
            HeroDraftEvent.objects.filter(
                draft=draft,
                event_type="round_timeout",
                metadata__auto_picked_hero=picked.hero_id,
            ).exists()
        )
        self.assertTrue(any(m["type"] == "herodraft.tick" for _, m in layer.sent))
