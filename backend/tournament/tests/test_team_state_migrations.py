import tempfile
from pathlib import Path

from django.db import IntegrityError, connection, connections
from django.db.migrations.executor import MigrationExecutor
from django.db.utils import ConnectionHandler
from django.test import SimpleTestCase

ALIAS = "team_state_migration"


class TeamStateMigrationTests(SimpleTestCase):
    databases = {"default"}

    def test_forward_reverse_forward_with_real_immutable_rows(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = {
                **connection.settings_dict,
                "NAME": str(Path(directory) / "migration.sqlite3"),
            }
            db = ConnectionHandler({"default": config, ALIAS: config})[ALIAS]
            connections[ALIAS] = db
            try:
                previous = [("tournament", "0003_game_scheduled_status_to_pending")]
                current = [("tournament", "0004_team_states")]
                db.ensure_connection()
                connection.ensure_connection()
                connection.connection.backup(db.connection)
                executor = MigrationExecutor(db)
                if (
                    "tournament",
                    "0004_team_states",
                ) in executor.loader.applied_migrations:
                    executor.migrate(previous)
                for _ in range(2):
                    executor = MigrationExecutor(db)
                    executor.migrate(current)
                    state = executor.loader.project_state(current)
                    model = state.apps.get_model("tournament", "TeamState")
                    with db.cursor() as cursor:
                        cursor.execute(
                            "INSERT INTO tournament_teamstate (id, team_identity_id, revision, schema_version, recorded_at, origin, payload) VALUES (%s, 1, 1, 1, CURRENT_TIMESTAMP, %s, %s)",
                            ["a" * 32, "creation", "{}"],
                        )
                        for sql in (
                            "UPDATE tournament_teamstate SET revision=2",
                            "DELETE FROM tournament_teamstate",
                        ):
                            with self.assertRaises(IntegrityError):
                                cursor.execute(sql)
                        cursor.execute(
                            "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=%s",
                            [model._meta.db_table],
                        )
                        self.assertEqual(len(cursor.fetchall()), 2)
                    MigrationExecutor(db).migrate(previous)
                    self.assertNotIn(
                        "tournament_teamstate", db.introspection.table_names()
                    )
                applied = MigrationExecutor(connection).loader.applied_migrations
                self.assertIn(current[0], applied)
            finally:
                db.close()
                del connections[ALIAS]
