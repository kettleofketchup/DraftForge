import ast
from contextvars import Context
from datetime import date, time, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.catalogs.registry import get_registry
from draft.catalogs.schemas import PresetSelection
from draft.catalogs.validation import ConfigurationError
from draft.models import (
    DraftTeam,
    HeroDraft,
    HeroDraftChatMembership,
    HeroDraftEvent,
)
from draft.rules import get_draft_rules
from draft.services import hero, heroes
from draft.services.configuration.creation import (
    DraftCreationError,
    create_draft_for_game,
)
from draft.services.configuration.registry import (
    RegistrySubject,
    bind_fixture_subject,
    unbind_fixture_subject,
)
from draft.services.hero import build_draft_rounds, new_herodraft_for_game
from draft.services.hero_chat import seed_draft_memberships
from draft.services.heroes import get_available_heroes
from events.models import Event, EventRepeater
from events.tournament_sync import create_tournament_for_event
from org.models import Organization
from tournament.models import Game, Team, Tournament

TOKEN = "creation-test-token"
INTERNAL_HEADERS = {"HTTP_X_INTERNAL_TOKEN": TOKEN}


def selection(
    key: str = "synthetic-deadlock-16", version: str = "1"
) -> dict[str, object]:
    return {"schema_version": 1, "preset_key": key, "preset_version": version}


@override_settings(
    TEST=True,
    DEBUG=True,
    RELEASE=False,
    NODE_ENV="test",
    INTERNAL_SERVICE_TOKEN=TOKEN,
)
class DraftCreationTests(TestCase):
    def setUp(self) -> None:
        self.n = 0
        self.staff = CustomUser.objects.create_user(
            username="creation_staff", password="x", is_staff=True
        )

    def bind(self, kind: str, pk: int, profile: str = "synthetic-v1") -> None:
        subject = RegistrySubject(kind=kind, pk=pk)
        bind_fixture_subject(subject, profile)
        self.addCleanup(unbind_fixture_subject, subject)

    def rebind(self, kind: str, pk: int, profile: str) -> None:
        unbind_fixture_subject(RegistrySubject(kind=kind, pk=pk))
        self.bind(kind, pk, profile)

    def tournament(
        self, *, config: dict[str, object] | None = None, **fields: Any
    ) -> Tournament:
        tournament = Tournament.objects.create(
            name="Creation", date_played=date.today(), **fields
        )
        if config is not None:
            options = tournament.get_draft_options(fresh=True)
            options.hero_draft_config = config
            options.save()
        return tournament

    def deadlock(
        self, config: dict[str, object] | None = None, **fields: Any
    ) -> Tournament:
        return self.tournament(config=config, game_type=2, people_per_team=6, **fields)

    def team(self, tournament: Tournament, captain: bool = True) -> Team:
        self.n += 1
        cap = (
            CustomUser.objects.create_user(username=f"creation{self.n}", password="x")
            if captain
            else None
        )
        team = Team.objects.create(
            tournament=tournament, name=f"Creation {self.n}", captain=cap
        )
        if cap is not None:
            team.members.add(cap)
        return team

    def game(self, tournament: Tournament, *, teams: bool = True) -> Game:
        if not teams:
            return Game.objects.create(tournament=tournament)
        return Game.objects.create(
            tournament=tournament,
            radiant_team=self.team(tournament),
            dire_team=self.team(tournament),
        )

    def assert_nothing_created(self, game: Game) -> None:
        self.assertFalse(HeroDraft.objects.nocache().filter(game_id=game.pk).exists())
        self.assertFalse(DraftTeam.objects.nocache().filter(draft__game=game).exists())
        self.assertFalse(
            HeroDraftChatMembership.objects.nocache().filter(draft__game=game).exists()
        )
        self.assertFalse(
            HeroDraftEvent.objects.nocache().filter(draft__game=game).exists()
        )

    def rules(self, draft: HeroDraft) -> tuple[tuple[int, ...], int]:
        rules = get_draft_rules(HeroDraft.objects.nocache().get(pk=draft.pk))
        return rules.hero_ids, len(rules.sequence)

    def test_dota_default_and_ownerless_game(self) -> None:
        dota = new_herodraft_for_game(self.game(self.tournament()))
        owner = self.tournament()
        loose = Game.objects.create(
            radiant_team=self.team(owner), dire_team=self.team(owner)
        )
        ownerless = new_herodraft_for_game(loose)
        expected = get_registry().default_dota().model_dump(mode="json")
        for draft in (dota, ownerless):
            with self.subTest(draft=draft.pk):
                stored = HeroDraft.objects.nocache().get(pk=draft.pk)
                self.assertEqual(stored.draft_config, expected)
                self.assertEqual(stored.configuration_revision, 1)
                self.assertEqual(stored.draft_teams.count(), 2)
                self.assertEqual(
                    self.rules(draft),
                    (tuple(expected["eligible_hero_ids"]), 24),
                )

    def test_synthetic_deadlock_orders_build_rounds_from_snapshot(self) -> None:
        for key, steps in (
            ("synthetic-deadlock-16", 16),
            ("synthetic-deadlock-18", 18),
        ):
            with self.subTest(key=key):
                tournament = self.deadlock(selection(key))
                self.bind("tournament", tournament.pk)
                draft = new_herodraft_for_game(self.game(tournament))
                self.assertEqual(draft.draft_config["game_type"], 2)
                self.assertEqual(draft.draft_config["sequence_source"]["key"], key)
                self.assertEqual(self.rules(draft), (tuple(range(1, 33)), steps))
                first, second = draft.draft_teams.order_by("pk")
                build_draft_rounds(draft, first, second)
                self.assertEqual(draft.rounds.count(), steps)
                self.assertEqual(draft.rounds.filter(action_type="pick").count(), 12)
                self.assertEqual(get_available_heroes(draft), list(range(1, 33)))

    def test_creates_deadlock_draft_from_event_preset(self) -> None:
        registry = get_registry()
        org = Organization.objects.create(name="Deadlock creation")
        for key, steps in (("deadlock-16", 16), ("deadlock-18", 18)):
            with self.subTest(key=key):
                event = Event.objects.create(
                    organization=org,
                    name=f"Deadlock {key}",
                    scheduled_at=timezone.now() + timedelta(days=3),
                    game_type=2,
                    people_per_team=6,
                    hero_draft_config=selection(key),
                )
                tournament = create_tournament_for_event(event)
                draft = create_draft_for_game(self.game(tournament).pk)
                expected = registry.resolve(
                    PresetSelection(preset_key=key, preset_version="1")
                )
                self.assertEqual(draft.draft_config, expected.model_dump(mode="json"))
                self.assertEqual(draft.draft_config["catalog_key"], "deadlock")
                hero_ids, count = self.rules(draft)
                self.assertEqual(hero_ids, expected.eligible_hero_ids)
                self.assertEqual(count, steps)
                first, second = draft.draft_teams.order_by("pk")
                build_draft_rounds(draft, first, second)
                self.assertEqual(draft.rounds.count(), steps)
                self.assertEqual(draft.rounds.filter(action_type="pick").count(), 12)

    def test_deadlock_without_usable_selection_fails_closed(self) -> None:
        cases = (
            ("deadlock_preset_required", None, "synthetic-v1"),
            ("hero_draft_preset_unknown", selection("no-such-preset"), "synthetic-v1"),
            ("hero_draft_preset_stale", selection(), "synthetic-withdrawn"),
            ("invalid_configuration", {"preset_key": 1}, "synthetic-v1"),
        )
        for code, config, profile in cases:
            with self.subTest(code=code):
                tournament = self.deadlock(config)
                self.bind("tournament", tournament.pk, profile)
                game = self.game(tournament)
                with self.assertRaises(ConfigurationError) as raised:
                    create_draft_for_game(game.pk)
                self.assertEqual(raised.exception.code, code)
                self.assert_nothing_created(game)

    def test_unbound_game_with_synthetic_selection_fails_closed(self) -> None:
        bound = self.deadlock(selection())
        self.bind("tournament", bound.pk)
        unrelated = self.game(self.deadlock(selection()))
        with self.assertRaises(ConfigurationError) as raised:
            create_draft_for_game(unrelated.pk)
        self.assertEqual(raised.exception.code, "hero_draft_preset_unknown")
        self.assert_nothing_created(unrelated)

    def test_missing_teams_or_captains_create_nothing(self) -> None:
        tournament = self.tournament()
        no_teams = self.game(tournament, teams=False)
        no_captain = Game.objects.create(
            tournament=tournament,
            radiant_team=self.team(tournament),
            dire_team=self.team(tournament, captain=False),
        )
        for game, code in (
            (no_teams, "game_teams_missing"),
            (no_captain, "game_captains_missing"),
        ):
            with self.subTest(code=code):
                with self.assertRaises(DraftCreationError) as raised:
                    create_draft_for_game(game.pk)
                self.assertEqual(raised.exception.code, code)
                self.assert_nothing_created(game)

    def test_foreign_team_assignment_fails_before_draft_creation(self) -> None:
        tournament = self.tournament()
        game = Game.objects.create(
            tournament=tournament,
            radiant_team=self.team(tournament),
            dire_team=self.team(self.tournament()),
        )
        with self.assertRaises(DraftCreationError) as raised:
            create_draft_for_game(game.pk)
        self.assertEqual(raised.exception.code, "game_team_tournament_mismatch")
        self.assert_nothing_created(game)

    def test_late_failure_rolls_back_draft_teams_and_memberships(self) -> None:
        game = self.game(self.tournament())

        def seed_then_fail(draft: HeroDraft) -> None:
            seed_draft_memberships(draft)
            self.assertTrue(
                HeroDraftChatMembership.objects.filter(draft=draft).exists()
            )
            raise RuntimeError("injected")

        with (
            patch(
                "draft.services.configuration.creation.seed_draft_memberships",
                side_effect=seed_then_fail,
            ),
            self.assertRaises(RuntimeError),
        ):
            create_draft_for_game(game.pk)
        self.assert_nothing_created(game)

    def test_idempotent_lookup_keeps_existing_snapshot(self) -> None:
        tournament = self.deadlock(selection())
        self.bind("tournament", tournament.pk)
        game = self.game(tournament)
        first = create_draft_for_game(game.pk)
        options = tournament.get_draft_options(fresh=True)
        options.hero_draft_config = selection("no-such-preset")
        options.save()
        again = create_draft_for_game(game.pk)
        self.assertEqual(again.pk, first.pk)
        self.assertEqual(again.draft_config, first.draft_config)
        self.assertEqual(DraftTeam.objects.filter(draft=first).count(), 2)

    def test_successor_applies_to_new_drafts_only(self) -> None:
        tournament = self.deadlock(selection())
        self.bind("tournament", tournament.pk)
        old = new_herodraft_for_game(self.game(tournament))
        self.rebind("tournament", tournament.pk, "synthetic-v2")
        new = new_herodraft_for_game(self.game(tournament))
        self.assertEqual(old.draft_config["sequence_source"]["version"], "1")
        self.assertEqual(new.draft_config["sequence_source"]["version"], "2")
        self.assertEqual(self.rules(old)[0], tuple(range(1, 33)))
        self.assertEqual(self.rules(new)[0], tuple(range(1, 32)) + (33,))
        self.assertEqual(
            tournament.get_draft_options(fresh=True).hero_draft_config, selection()
        )

    def test_repeater_inheritance_across_version_bump_and_withdrawal(self) -> None:
        org = Organization.objects.create(name="Creation series")
        repeater = EventRepeater.objects.create(
            organization=org,
            name="Series",
            frequency="weekly",
            starts_at=date(2026, 12, 1),
            time_of_day=time(12),
            game_type=2,
            people_per_team=6,
            hero_draft_config=selection(),
        )
        self.bind("repeater", repeater.pk)
        event = Event.objects.create(
            organization=org,
            event_repeater=repeater,
            name="Weekly",
            scheduled_at=timezone.now() + timedelta(days=3),
            game_type=2,
            people_per_team=6,
            hero_draft_config=selection(),
        )
        tournament = create_tournament_for_event(event)
        old = new_herodraft_for_game(self.game(tournament))
        self.rebind("repeater", repeater.pk, "synthetic-v2")
        new = new_herodraft_for_game(self.game(tournament))
        self.assertEqual(self.rules(old)[0], tuple(range(1, 33)))
        self.assertEqual(self.rules(new)[0], tuple(range(1, 32)) + (33,))
        self.rebind("repeater", repeater.pk, "synthetic-withdrawn")
        blocked = self.game(tournament)
        with self.assertRaises(ConfigurationError) as raised:
            create_draft_for_game(blocked.pk)
        self.assertEqual(raised.exception.code, "hero_draft_preset_stale")
        repeater.refresh_from_db()
        event.refresh_from_db()
        for owner in (repeater, event, tournament.get_draft_options(fresh=True)):
            self.assertEqual(owner.hero_draft_config, selection())

    def test_fresh_context_creation_resolves_persisted_binding(self) -> None:
        tournament = self.deadlock(selection())
        self.bind("tournament", tournament.pk)
        game = self.game(tournament)
        result = Context().run(create_draft_for_game, game.pk)
        self.assertEqual(result.draft_config["game_type"], 2)

    def test_public_create_then_separate_get(self) -> None:
        tournament = self.deadlock(selection())
        game = self.game(tournament)
        self.bind("game", game.pk)
        creator = APIClient()
        creator.force_authenticate(self.staff)
        with (
            patch("draft.views.hero.broadcast_herodraft_event"),
            patch("draft.views.hero.notify_herodraft_created"),
        ):
            created = creator.post(f"/api/games/{game.pk}/create-herodraft/")
        self.assertEqual(created.status_code, 201, created.data)
        reader = APIClient()
        fetched = reader.get(f"/api/herodraft/{created.data['id']}/")
        self.assertEqual(fetched.status_code, 200)
        stored = HeroDraft.objects.nocache().get(pk=created.data["id"])
        self.assertEqual(stored.draft_config["catalog_key"], "synthetic-deadlock")

    def test_public_create_rejection_rolls_back_team_assignment(self) -> None:
        tournament = self.deadlock()
        game = self.game(tournament, teams=False)
        radiant, dire = self.team(tournament), self.team(tournament)
        client = APIClient()
        client.force_authenticate(self.staff)
        with (
            patch("draft.views.hero.broadcast_herodraft_event") as broadcast,
            patch("draft.views.hero.bracket_changed_on_commit") as bracket,
            patch("draft.views.hero.notify_herodraft_created") as notify,
        ):
            response = client.post(
                f"/api/games/{game.pk}/create-herodraft/",
                {"radiant_team_id": radiant.pk, "dire_team_id": dire.pk},
                format="json",
            )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "deadlock_preset_required")
        game.refresh_from_db()
        self.assertIsNone(game.radiant_team_id)
        self.assertIsNone(game.dire_team_id)
        self.assert_nothing_created(game)
        broadcast.assert_not_called()
        bracket.assert_not_called()
        notify.assert_not_called()

    def test_public_create_policies_unchanged(self) -> None:
        game = self.game(self.tournament())
        outsider = CustomUser.objects.create_user(username="outsider", password="x")
        client = APIClient()
        client.force_authenticate(outsider)
        self.assertEqual(
            client.post(f"/api/games/{game.pk}/create-herodraft/").status_code, 403
        )
        self.assertEqual(
            APIClient().post(f"/api/games/{game.pk}/create-herodraft/").status_code,
            403,
        )
        self.assert_nothing_created(game)

    def internal(self) -> APIClient:
        client = APIClient()
        client.credentials(**INTERNAL_HEADERS)
        return client

    def test_internal_post_creates_bound_draft_and_rejects_invalid(self) -> None:
        bound = self.deadlock(selection())
        game = self.game(bound)
        self.bind("game", game.pk)
        response = self.internal().post(
            f"/api/internal/games/{game.pk}/create-herodraft/"
        )
        self.assertEqual(response.status_code, 201, response.data)
        again = self.internal().post(f"/api/internal/games/{game.pk}/create-herodraft/")
        self.assertEqual(again.data, {"id": response.data["id"], "created": False})
        fetched = APIClient().get(f"/api/herodraft/{response.data['id']}/")
        self.assertEqual(fetched.status_code, 200)

        blocked = self.game(self.deadlock())
        response = self.internal().post(
            f"/api/internal/games/{blocked.pk}/create-herodraft/"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "deadlock_preset_required")
        self.assert_nothing_created(blocked)

        no_captain_t = self.tournament()
        no_captain = Game.objects.create(
            tournament=no_captain_t,
            radiant_team=self.team(no_captain_t),
            dire_team=self.team(no_captain_t, captain=False),
        )
        response = self.internal().post(
            f"/api/internal/games/{no_captain.pk}/create-herodraft/"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "game_captains_missing")

        self.assertEqual(
            APIClient()
            .post(f"/api/internal/games/{game.pk}/create-herodraft/")
            .status_code,
            403,
        )

    @patch("draft.views.hero_internal.log")
    def test_sweep_lists_only_supported_configurations(self, log: MagicMock) -> None:
        live = {"auto_create_hero_drafts": True, "state": "in_progress"}
        dota = self.game(self.tournament(**live))
        bound_t = self.deadlock(selection(), **live)
        self.bind("tournament", bound_t.pk)
        bound = self.game(bound_t)
        legacy_t = self.deadlock(**live)
        self.game(legacy_t)
        self.game(legacy_t)
        stale_t = self.deadlock(selection(), **live)
        self.bind("tournament", stale_t.pk, "synthetic-withdrawn")
        self.game(stale_t)
        unrelated_t = self.deadlock(selection(), **live)
        self.game(unrelated_t)

        response = self.internal().get(
            "/api/internal/tournaments/auto-herodraft-games/"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.json()], [dota.pk, bound.pk])
        skipped = {
            call.kwargs["tournament_id"]: call.kwargs
            for call in log.warning.call_args_list
            if call.args == ("herodraft_sweep_skipped",)
        }
        self.assertEqual(
            {pk: row["reason"] for pk, row in skipped.items()},
            {
                legacy_t.pk: "deadlock_preset_required",
                stale_t.pk: "hero_draft_preset_stale",
                unrelated_t.pk: "hero_draft_preset_unknown",
            },
        )
        self.assertEqual(skipped[legacy_t.pk]["skipped_games"], 2)
        for row in skipped.values():
            self.assertEqual(row["system"], "herodraft")

        created = self.internal().post(
            f"/api/internal/games/{bound.pk}/create-herodraft/"
        )
        self.assertEqual(created.status_code, 201)
        response = self.internal().get(
            "/api/internal/tournaments/auto-herodraft-games/"
        )
        self.assertEqual([row["id"] for row in response.json()], [dota.pk])


class SnapshotRulesTests(TestCase):
    def test_missing_or_corrupt_snapshot_raises(self) -> None:
        with self.assertRaises(ConfigurationError) as raised:
            get_draft_rules(HeroDraft())
        self.assertEqual(raised.exception.code, "draft_configuration_missing")
        tournament = Tournament.objects.create(name="Rules", date_played=date.today())
        draft = HeroDraft.objects.create(
            game=Game.objects.create(tournament=tournament)
        )
        draft.draft_config = {**draft.draft_config, "eligible_hero_ids": [1, 2]}
        with self.assertRaises(ConfigurationError):
            get_draft_rules(draft)

    def test_rules_follow_persisted_snapshot(self) -> None:
        draft = HeroDraft.objects.create(game=Game.objects.create(tournament=None))
        rules = get_draft_rules(draft)
        snapshot = draft.draft_config
        self.assertEqual(rules.hero_ids, tuple(snapshot["eligible_hero_ids"]))
        self.assertEqual(
            rules.sequence,
            tuple(
                (step["team"] == "first", step["action"])
                for step in snapshot["sequence"]
            ),
        )

    def test_global_dota_runtime_exports_removed(self) -> None:
        self.assertFalse(hasattr(hero, "CAPTAINS_MODE_SEQUENCE"))
        self.assertFalse(hasattr(hero, "ALL_HERO_IDS"))
        self.assertFalse(hasattr(heroes, "ALL_HERO_IDS"))

    def test_catalogs_and_models_have_no_web_imports(self) -> None:
        root = Path(__file__).resolve().parents[1]
        forbidden = ("rest_framework", "draft.views", "draft.serializers", "events")
        for path in [*root.glob("catalogs/*.py"), *root.glob("models/*.py")]:
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                names = (
                    [node.module or ""]
                    if isinstance(node, ast.ImportFrom)
                    else [a.name for a in node.names]
                    if isinstance(node, ast.Import)
                    else []
                )
                for name in names:
                    with self.subTest(module=path.name, name=name):
                        self.assertFalse(name.startswith(forbidden))
