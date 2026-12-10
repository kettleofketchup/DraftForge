import contextvars
import json
import threading
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any
from unittest.mock import patch

from django.db import connection
from django.db.models import QuerySet
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from structlog.testing import capture_logs

from app.models import CustomUser
from draft.models import (
    HeroDraft,
    HeroDraftChatMembership,
    HeroDraftChatMessage,
    HeroDraftRound,
    HeroDraftState,
)
from draft.services.configuration.creation import create_draft_for_game
from draft.services.configuration.registry import (
    RegistrySubject,
    bind_fixture_subject,
    unbind_fixture_subject,
)
from draft.services.configuration.reset import reset_for_staff
from draft.services.hero_chat import (
    ChatError,
    ChatViewer,
    PostResult,
    post_suggestion,
    resolve_chat_viewer,
    visible_messages,
    withdraw_suggestion,
)
from tournament.models import Game, Team, Tournament

Kind = HeroDraftChatMessage.Kind


class SuggestionFixtureMixin:
    def build(self, *, deadlock: bool, preset: str = "synthetic-deadlock-16") -> None:
        self.cap_a = CustomUser.objects.create_user(username="cs_cap_a")
        self.mem_a = CustomUser.objects.create_user(username="cs_mem_a")
        self.cap_b = CustomUser.objects.create_user(username="cs_cap_b")
        self.cap_c = CustomUser.objects.create_user(username="cs_cap_c")
        self.tournament = Tournament.objects.create(
            name="Suggestions", date_played=date.today()
        )
        self.team_a = Team.objects.create(
            tournament=self.tournament, name="CS A", captain=self.cap_a
        )
        self.team_b = Team.objects.create(
            tournament=self.tournament, name="CS B", captain=self.cap_b
        )
        self.team_c = Team.objects.create(
            tournament=self.tournament, name="CS C", captain=self.cap_c
        )
        self.team_a.members.add(self.mem_a)
        self.game = Game.objects.create(
            tournament=self.tournament,
            radiant_team=self.team_a,
            dire_team=self.team_b,
        )
        if deadlock:
            self.tournament.game_type = 2
            self.tournament.people_per_team = 6
            self.tournament.save()
            options = self.tournament.get_draft_options(fresh=True)
            options.hero_draft_config = {
                "schema_version": 1,
                "preset_key": preset,
                "preset_version": "1",
            }
            options.save()
            if preset.startswith("synthetic-"):
                subject = RegistrySubject(kind="game", pk=self.game.pk)
                bind_fixture_subject(subject, "synthetic-v1")
                self.addCleanup(unbind_fixture_subject, subject)
        self.draft: HeroDraft = create_draft_for_game(self.game.pk)
        HeroDraft.objects.filter(pk=self.draft.pk).update(state=HeroDraftState.DRAFTING)

    def viewer(self, user: CustomUser) -> ChatViewer:
        return resolve_chat_viewer(self.draft.pk, user)

    def suggest(
        self, user: CustomUser, hero_id: object, viewer: ChatViewer | None = None
    ) -> PostResult:
        return post_suggestion(
            self.draft.pk,
            user,
            Kind.SUGGEST_PICK,
            hero_id,
            viewer or self.viewer(user),
        )

    def use_hero(self, hero_id: int) -> None:
        HeroDraftRound.objects.create(
            draft=self.draft,
            draft_team=self.draft.draft_teams.order_by("pk").first(),
            round_number=HeroDraftRound.objects.filter(draft=self.draft).count() + 1,
            action_type="pick",
            hero_id=hero_id,
            state="completed",
        )

    def corrupt(self, snapshot: object) -> None:
        with connection.cursor() as cursor:
            table = connection.ops.quote_name(HeroDraft._meta.db_table)
            cursor.execute(
                f"UPDATE {table} SET draft_config = %s WHERE id = %s",
                [json.dumps(snapshot), self.draft.pk],
            )

    def assert_rejected(self, code: str, fn: Callable[[], object]) -> None:
        before = HeroDraftChatMessage.objects.count()
        with self.assertRaises(ChatError) as ctx:
            fn()
        self.assertEqual(ctx.exception.code, code)
        self.assertEqual(HeroDraftChatMessage.objects.count(), before)


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class LockedSuggestionTests(SuggestionFixtureMixin, TestCase):
    def setUp(self) -> None:
        self.build(deadlock=False)

    def test_suggestion_locks_the_draft_row_before_persisting(self) -> None:
        locked: list[type] = []
        original = QuerySet.select_for_update

        def record(qs: QuerySet, *args: Any, **kwargs: Any) -> QuerySet:
            locked.append(qs.model)
            return original(qs, *args, **kwargs)

        viewer = self.viewer(self.mem_a)
        with patch.object(QuerySet, "select_for_update", autospec=True) as sfu:
            sfu.side_effect = record
            self.suggest(self.mem_a, 74, viewer)
        self.assertIn(HeroDraft, locked)

    def test_withdraw_locks_the_draft_row(self) -> None:
        self.suggest(self.mem_a, 74)
        locked: list[type] = []
        original = QuerySet.select_for_update

        def record(qs: QuerySet, *args: Any, **kwargs: Any) -> QuerySet:
            locked.append(qs.model)
            return original(qs, *args, **kwargs)

        viewer = self.viewer(self.mem_a)
        with patch.object(QuerySet, "select_for_update", autospec=True) as sfu:
            sfu.side_effect = record
            withdraw_suggestion(
                self.draft.pk, self.mem_a, Kind.SUGGEST_PICK, 74, viewer
            )
        self.assertIn(HeroDraft, locked)

    def test_stale_member_viewer_is_rejected_without_write(self) -> None:
        stale = self.viewer(self.mem_a)
        self.team_a.members.remove(self.mem_a)
        self.assert_rejected(
            "not_participant", lambda: self.suggest(self.mem_a, 74, stale)
        )

    def test_stale_viewer_after_slot_replacement_is_rejected(self) -> None:
        stale = self.viewer(self.cap_a)
        self.game.radiant_team = self.team_c
        self.game.save()
        HeroDraft.objects.filter(pk=self.draft.pk).update(state=HeroDraftState.DRAFTING)
        self.assert_rejected(
            "not_participant", lambda: self.suggest(self.cap_a, 74, stale)
        )

    def test_result_uses_current_membership_tenure(self) -> None:
        stale = self.viewer(self.mem_a)
        now = timezone.now() + timedelta(seconds=1)
        HeroDraftChatMembership.objects.filter(
            draft=self.draft, user=self.mem_a, left_at__isnull=True
        ).update(joined_at=now)
        result = self.suggest(self.mem_a, 74, stale)
        self.assertEqual(result.viewer.joined_at, now)
        self.assertNotEqual(result.viewer.joined_at, stale.joined_at)

    def test_closed_membership_is_not_reopened_by_a_stale_post(self) -> None:
        stale = self.viewer(self.mem_a)
        HeroDraftChatMembership.objects.filter(
            draft=self.draft, user=self.mem_a, left_at__isnull=True
        ).update(left_at=timezone.now())
        self.assert_rejected(
            "not_participant", lambda: self.suggest(self.mem_a, 74, stale)
        )
        self.assertFalse(
            HeroDraftChatMembership.objects.filter(
                draft=self.draft, user=self.mem_a, left_at__isnull=True
            ).exists()
        )

    def test_stale_post_after_reset_observes_inactive_state_and_keeps_history(
        self,
    ) -> None:
        self.suggest(self.mem_a, 74)
        stale = self.viewer(self.mem_a)
        reset_for_staff(self.draft.pk)
        self.assert_rejected(
            "draft_inactive", lambda: self.suggest(self.mem_a, 74, stale)
        )
        self.assertEqual(HeroDraftChatMessage.objects.count(), 1)

    def test_stale_withdraw_viewer_is_rejected_without_write(self) -> None:
        self.suggest(self.mem_a, 74)
        stale = self.viewer(self.mem_a)
        self.team_a.members.remove(self.mem_a)
        self.assert_rejected(
            "not_participant",
            lambda: withdraw_suggestion(
                self.draft.pk, self.mem_a, Kind.SUGGEST_PICK, 74, stale
            ),
        )

    def test_hero_picked_after_viewer_resolution_is_unavailable(self) -> None:
        viewer = self.viewer(self.mem_a)
        self.use_hero(74)
        self.assert_rejected(
            "hero_unavailable", lambda: self.suggest(self.mem_a, 74, viewer)
        )

    def test_withdraw_of_since_picked_hero_still_allowed(self) -> None:
        self.suggest(self.mem_a, 74)
        self.use_hero(74)
        result = withdraw_suggestion(
            self.draft.pk, self.mem_a, Kind.SUGGEST_PICK, 74, self.viewer(self.mem_a)
        )
        self.assertEqual(result.message["kind"], Kind.UNSUGGEST_PICK)

    def test_corrupt_snapshot_rejects_neutrally_and_logs_defect(self) -> None:
        self.corrupt({"schema_version": 1, "game_type": 9})
        with capture_logs() as logs:
            self.assert_rejected("unavailable", lambda: self.suggest(self.mem_a, 74))
        defects = [e for e in logs if e["event"] == "suggestion_configuration_invalid"]
        self.assertEqual(len(defects), 1)
        self.assertEqual(defects[0]["system"], "herodraft")
        self.assertEqual(defects[0]["subsystem"], "chat")
        self.assertNotIn("hero_id", defects[0])

    def test_inactive_and_closed_rules_unchanged(self) -> None:
        for state, code in (
            (HeroDraftState.PAUSED, "draft_inactive"),
            (HeroDraftState.COMPLETED, "draft_closed"),
        ):
            with self.subTest(state=state):
                HeroDraft.objects.filter(pk=self.draft.pk).update(state=state)
                self.assert_rejected(code, lambda: self.suggest(self.mem_a, 74))


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class SyntheticSuggestionTests(SuggestionFixtureMixin, TestCase):
    def setUp(self) -> None:
        self.build(deadlock=True)

    def test_colliding_id_is_suggestable_and_dota_only_id_is_not(self) -> None:
        result = self.suggest(self.mem_a, 1)
        self.assertEqual(result.message["hero_id"], 1)
        self.assert_rejected("hero_unavailable", lambda: self.suggest(self.mem_a, 74))

    def test_copied_synthetic_snapshot_on_unbound_draft_is_rejected(self) -> None:
        snapshot = HeroDraft.objects.nocache().get(pk=self.draft.pk).draft_config
        unbind_fixture_subject(RegistrySubject(kind="game", pk=self.game.pk))
        self.corrupt(snapshot)
        self.assert_rejected("unavailable", lambda: self.suggest(self.mem_a, 1))


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class DeadlockSuggestionTests(SuggestionFixtureMixin, TestCase):
    def setUp(self) -> None:
        self.build(deadlock=True, preset="deadlock-16")

    def test_deadlock_suggestion_stays_team_private(self) -> None:
        self.assertEqual(self.draft.draft_config["catalog_key"], "deadlock")
        result = self.suggest(self.mem_a, 87)
        self.assertEqual(result.message["hero_id"], 87)
        row = HeroDraftChatMessage.objects.get(public_id=result.message["id"])
        self.assertEqual((row.channel, row.team_id), ("team", self.team_a.pk))
        outsider = CustomUser.objects.create_user(username="cs_outsider")
        for user, sees in (
            (self.cap_a, True),
            (self.mem_a, True),
            (self.cap_b, False),
            (outsider, False),
        ):
            with self.subTest(user=user.username):
                ids = [
                    m["id"] for m in visible_messages(self.draft.pk, self.viewer(user))
                ]
                self.assertEqual(result.message["id"] in ids, sees)
        for hero_id in (86, 88, 74):
            with self.subTest(hero_id=hero_id):
                self.assert_rejected(
                    "hero_unavailable", lambda h=hero_id: self.suggest(self.mem_a, h)
                )


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class FreshContextSuggestionTests(SuggestionFixtureMixin, TransactionTestCase):
    def setUp(self) -> None:
        self.build(deadlock=True)

    def test_suggestion_from_empty_context_thread_uses_bound_registry(self) -> None:
        outcome: dict[str, Any] = {}

        def run() -> None:
            try:
                viewer = resolve_chat_viewer(self.draft.pk, self.mem_a)
                outcome["result"] = post_suggestion(
                    self.draft.pk, self.mem_a, Kind.SUGGEST_BAN, 1, viewer
                )
            except Exception as exc:  # noqa: BLE001
                outcome["error"] = exc
            finally:
                connection.close()

        thread = threading.Thread(target=contextvars.Context().run, args=(run,))
        thread.start()
        thread.join(timeout=10)
        self.assertNotIn("error", outcome)
        row = HeroDraftChatMessage.objects.get(
            public_id=outcome["result"].message["id"]
        )
        self.assertEqual(
            (row.kind, row.hero_id, row.channel), (Kind.SUGGEST_BAN, 1, "team")
        )
        self.assertEqual(row.team_id, self.team_a.pk)
