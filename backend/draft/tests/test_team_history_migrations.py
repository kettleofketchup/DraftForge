import tempfile
from pathlib import Path

from django.db import IntegrityError, connection, connections
from django.db.migrations.executor import MigrationExecutor
from django.db.utils import ConnectionHandler
from django.test import SimpleTestCase

ALIAS = "draft_history_migration"


class DraftHistoryMigrationTests(SimpleTestCase):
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
                previous = [("draft", "0007_draftround_drafting_team")]
                current = [("draft", "0008_team_history")]
                db.ensure_connection()
                connection.ensure_connection()
                connection.connection.backup(db.connection)
                executor = MigrationExecutor(db)
                if current[0] in executor.loader.applied_migrations:
                    executor.migrate(previous)
                for _ in range(2):
                    executor = MigrationExecutor(db)
                    executor.migrate(current)
                    with db.cursor() as cursor:
                        cursor.execute(
                            "INSERT INTO draft_drafthistoryrun (id, draft_identity_id, draft_style, origin, recorded_at) VALUES (%s, 1, 'snake', 'new_run', CURRENT_TIMESTAMP)",
                            ["b" * 32],
                        )
                        cursor.execute(
                            "INSERT INTO draft_draftcheckpoint (id, run_id, sequence, kind, recorded_at, context) VALUES (%s, %s, 1, 'initialized', CURRENT_TIMESTAMP, '{}')",
                            ["c" * 32, "b" * 32],
                        )
                        for table in ("draft_drafthistoryrun", "draft_draftcheckpoint"):
                            for sql in (
                                f"UPDATE {table} SET recorded_at = recorded_at",
                                f"DELETE FROM {table}",
                            ):
                                with self.assertRaises(IntegrityError):
                                    cursor.execute(sql)
                            cursor.execute(
                                "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=%s",
                                [table],
                            )
                            self.assertEqual(len(cursor.fetchall()), 2)
                    MigrationExecutor(db).migrate(previous)
                    tables = db.introspection.table_names()
                    self.assertNotIn("draft_draftcheckpoint", tables)
                    self.assertNotIn("draft_drafthistoryrun", tables)
                applied = MigrationExecutor(connection).loader.applied_migrations
                self.assertIn(current[0], applied)
            finally:
                db.close()
                del connections[ALIAS]
