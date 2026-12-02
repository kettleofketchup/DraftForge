import tempfile
from pathlib import Path

from django.db import IntegrityError, connection, connections
from django.db.migrations.executor import MigrationExecutor
from django.db.utils import ConnectionHandler
from django.test import SimpleTestCase
from django.utils import timezone

ALIAS = "game_lineup_migration"
PREVIOUS = [("tournament", "0006_tournament_deletion_base_manager")]
CURRENT = [("tournament", "0007_game_lineups")]


class GameLineupMigrationTests(SimpleTestCase):
    databases = {"default"}

    def test_existing_games_classified_and_triggers_reversible(self) -> None:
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
                if CURRENT[0] in executor.loader.applied_migrations:
                    executor.migrate(PREVIOUS)
                old = MigrationExecutor(db).loader.project_state(PREVIOUS).apps
                tournament = (
                    old.get_model("tournament", "Tournament")
                    .objects.using(ALIAS)
                    .create(name="Legacy cup", date_played=timezone.now())
                )
                Team = old.get_model("tournament", "Team")
                radiant = Team.objects.using(ALIAS).create(
                    name="Legacy radiant", tournament=tournament
                )
                dire = Team.objects.using(ALIAS).create(
                    name="Legacy dire", tournament=tournament
                )
                Game = old.get_model("tournament", "Game")
                ids = {
                    status: Game.objects.using(ALIAS)
                    .create(
                        tournament=tournament,
                        status=status,
                        position=index,
                        radiant_team=radiant,
                        dire_team=dire,
                        winning_team=radiant if status == "completed" else None,
                    )
                    .pk
                    for index, status in enumerate(("pending", "live", "completed"))
                }
                for _ in range(2):
                    MigrationExecutor(db).migrate(CURRENT)
                    with db.cursor() as cursor:
                        cursor.execute(
                            "SELECT id, historical_lineup_status, active_lineup_id, lineup_version, radiant_team_identity_id, dire_team_identity_id, winning_team_identity_id FROM app_game"
                        )
                        rows = {row[0]: row[1:] for row in cursor.fetchall()}
                        self.assertEqual(
                            rows[ids["pending"]],
                            ("live_preview", None, 0, radiant.pk, dire.pk, None),
                        )
                        self.assertEqual(
                            rows[ids["live"]],
                            ("unknown_pre_rollout", None, 0, radiant.pk, dire.pk, None),
                        )
                        self.assertEqual(
                            rows[ids["completed"]],
                            (
                                "unknown_pre_rollout",
                                None,
                                0,
                                radiant.pk,
                                dire.pk,
                                radiant.pk,
                            ),
                        )
                        cursor.execute(
                            "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='tournament_gamelineuprevision'"
                        )
                        self.assertEqual(len(cursor.fetchall()), 2)
                        for state_id, team_id in (
                            ("a" * 32, radiant.pk),
                            ("b" * 32, dire.pk),
                        ):
                            cursor.execute(
                                "INSERT OR IGNORE INTO tournament_teamstate (id, team_identity_id, revision, schema_version, recorded_at, origin, payload) VALUES (%s, %s, 1, 1, CURRENT_TIMESTAMP, 'creation', '{}')",
                                [state_id, team_id],
                            )
                        cursor.execute(
                            "INSERT INTO tournament_gamelineuprevision (id, game_identity_id, version, kind, recorded_at, radiant_state_id, dire_state_id, radiant_team_identity_id, dire_team_identity_id, reason) VALUES (%s, %s, 1, 'explicit_lock', CURRENT_TIMESTAMP, %s, %s, %s, %s, '')",
                            [
                                "c" * 32,
                                ids["pending"],
                                "a" * 32,
                                "b" * 32,
                                radiant.pk,
                                dire.pk,
                            ],
                        )
                        for sql in (
                            "UPDATE tournament_gamelineuprevision SET reason = 'x'",
                            "DELETE FROM tournament_gamelineuprevision",
                        ):
                            with self.assertRaises(IntegrityError):
                                cursor.execute(sql)
                    MigrationExecutor(db).migrate(PREVIOUS)
                    self.assertNotIn(
                        "tournament_gamelineuprevision",
                        db.introspection.table_names(),
                    )
                MigrationExecutor(db).migrate(CURRENT)
                applied = MigrationExecutor(connection).loader.applied_migrations
                self.assertIn(CURRENT[0], applied)
            finally:
                db.close()
                del connections[ALIAS]
