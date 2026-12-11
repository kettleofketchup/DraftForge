import ast
import importlib
import tempfile
from datetime import timedelta
from pathlib import Path

from django.apps.registry import Apps
from django.db import connection, connections
from django.db.migrations.executor import MigrationExecutor
from django.db.utils import ConnectionHandler
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from draft.catalogs.registry import get_registry


def dota_v1_snapshot() -> dict[str, object]:
    registry = get_registry()
    preset = registry._presets[("dota-captains", "1")]
    return registry._snapshot(preset).model_dump(mode="json")


ALIAS = "draft_configuration_migration"
OLD = [
    ("draft", "0003_team_history"),
    ("events", "0049_allow_spot_transfer"),
]
NEW = [
    ("draft", "0004_hero_draft_configuration"),
    ("events", "0050_hero_draft_configuration"),
]


def _state_apps(executor: MigrationExecutor, targets: list[tuple[str, str]]) -> Apps:
    pinned = {app for app, _ in targets}
    nodes = [
        node for node in executor.loader.graph.leaf_nodes() if node[0] not in pinned
    ]
    return executor.loader.project_state(nodes + targets).apps


class ConfigurationMigrationTests(SimpleTestCase):
    databases = {"default"}

    def test_migration_is_frozen_and_does_not_import_runtime_configuration(
        self,
    ) -> None:
        module = importlib.import_module(
            "draft.migrations.0004_hero_draft_configuration"
        )
        tree = ast.parse(Path(module.__file__).read_text())
        imports = [
            node.module or ""
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
        ] + [
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        ]
        self.assertFalse(
            any(
                name.startswith(("draft.catalogs", "draft.models", "draft.services"))
                for name in imports
            )
        )
        self.assertEqual(module.FROZEN_DOTA_V1, dota_v1_snapshot())

    def test_backfill_preserves_every_historical_row_and_batches_all_parent_types(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = {
                **connection.settings_dict,
                "NAME": str(Path(directory) / "migration.sqlite3"),
            }
            db = ConnectionHandler({"default": config, ALIAS: config})[ALIAS]
            connections[ALIAS] = db
            try:
                db.ensure_connection()
                connection.ensure_connection()
                connection.connection.backup(db.connection)
                executor = MigrationExecutor(db)
                executor.migrate(OLD)
                old_apps = _state_apps(executor, OLD)
                Tournament = old_apps.get_model("tournament", "Tournament")
                Game = old_apps.get_model("tournament", "Game")
                HeroDraft = old_apps.get_model("draft", "HeroDraft")
                Team = old_apps.get_model("tournament", "Team")
                DraftTeam = old_apps.get_model("draft", "DraftTeam")
                Round = old_apps.get_model("draft", "HeroDraftRound")
                Message = old_apps.get_model("draft", "HeroDraftChatMessage")
                Membership = old_apps.get_model("draft", "HeroDraftChatMembership")
                User = old_apps.get_model("app", "CustomUser")
                user = User.objects.using(ALIAS).create(
                    username="migration-config-user"
                )
                now = timezone.now()
                drafts = []
                for game_type in (1, 2, None):
                    tournament = (
                        None
                        if game_type is None
                        else Tournament.objects.using(ALIAS).create(
                            name="Migration parent",
                            date_played=now,
                            game_type=game_type,
                        )
                    )
                    game = Game.objects.using(ALIAS).create(
                        tournament_id=None if tournament is None else tournament.pk
                    )
                    draft = HeroDraft.objects.using(ALIAS).create(
                        game_id=game.pk,
                        state="drafting",
                        timer_enabled=False,
                        grace_time_ms=12345,
                        paused_at=now,
                    )
                    drafts.append(draft.pk)
                    team = Team.objects.using(ALIAS).create(
                        name="Migration team", captain_id=user.pk
                    )
                    slot = DraftTeam.objects.using(ALIAS).create(
                        draft_id=draft.pk,
                        tournament_team_id=team.pk,
                        reserve_time_remaining=4321,
                    )
                    Round.objects.using(ALIAS).create(
                        draft_id=draft.pk,
                        draft_team_id=slot.pk,
                        round_number=1,
                        action_type="pick",
                        hero_id=1,
                        state="completed",
                        started_at=now,
                        completed_at=now,
                    )
                    for kind, body, hero_id in (
                        ("text", "Preserved history", None),
                        ("suggest_pick", "", 2),
                    ):
                        Message.objects.using(ALIAS).create(
                            draft_id=draft.pk,
                            team_id=team.pk,
                            channel="team",
                            sender_id=user.pk,
                            kind=kind,
                            body=body,
                            hero_id=hero_id,
                        )
                    Membership.objects.using(ALIAS).create(
                        draft_id=draft.pk,
                        team_id=team.pk,
                        user_id=user.pk,
                        joined_at=now - timedelta(hours=2),
                        left_at=now - timedelta(hours=1),
                    )
                    Membership.objects.using(ALIAS).create(
                        draft_id=draft.pk,
                        team_id=team.pk,
                        user_id=user.pk,
                        joined_at=now,
                    )
                module = importlib.import_module(
                    "draft.migrations.0004_hero_draft_configuration"
                )
                extra_games = Game.objects.using(ALIAS).bulk_create(
                    [Game() for _ in range(module.BATCH_SIZE * 2 + 1)]
                )
                HeroDraft.objects.using(ALIAS).bulk_create(
                    [HeroDraft(game_id=g.pk) for g in extra_games]
                )
                names = (
                    "HeroDraft",
                    "DraftTeam",
                    "HeroDraftRound",
                    "HeroDraftChatMessage",
                    "HeroDraftChatMembership",
                )
                before = {
                    name: list(
                        old_apps.get_model("draft", name)
                        .objects.using(ALIAS)
                        .order_by("pk")
                        .values()
                    )
                    for name in names
                }
                executor = MigrationExecutor(db)
                with CaptureQueriesContext(db) as queries:
                    executor.migrate(NEW)
                new_apps = _state_apps(executor, NEW)
                rows = list(
                    new_apps.get_model("draft", "HeroDraft")
                    .objects.using(ALIAS)
                    .order_by("pk")
                    .values()
                )
                self.assertEqual(len(rows), len(extra_games) + 3)
                for row in rows:
                    self.assertEqual(
                        row["draft_config"],
                        dota_v1_snapshot(),
                    )
                    self.assertEqual(row["configuration_revision"], 1)
                for name in names:
                    after = list(
                        new_apps.get_model("draft", name)
                        .objects.using(ALIAS)
                        .order_by("pk")
                        .values()
                    )
                    if name == "HeroDraft":
                        for row in after:
                            row.pop("draft_config")
                            row.pop("configuration_revision")
                    self.assertEqual(after, before[name])
                updates = [
                    q["sql"]
                    for q in queries
                    if q["sql"].startswith('UPDATE "app_herodraft"')
                ]
                self.assertGreaterEqual(len(updates), 3)
                for model_name in ("Event", "EventRepeater", "OrgEventDefaults"):
                    self.assertTrue(
                        new_apps.get_model("events", model_name)
                        ._meta.get_field("hero_draft_config")
                        .null
                    )
                self.assertTrue(
                    new_apps.get_model("draft", "DraftOptions")
                    ._meta.get_field("hero_draft_config")
                    .null
                )
            finally:
                db.close()
                del connections[ALIAS]
