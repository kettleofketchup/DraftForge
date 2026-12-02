import re
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper

IMMUTABLE_TRIGGERS: dict[str, tuple[str, ...]] = {
    "tournament_teamstate": ("teamstate_no_update", "teamstate_no_delete"),
    "tournament_gamelineuprevision": (
        "gamelineuprevision_no_update",
        "gamelineuprevision_no_delete",
    ),
    "draft_drafthistoryrun": (
        "drafthistoryrun_no_update",
        "drafthistoryrun_no_delete",
    ),
    "draft_draftcheckpoint": (
        "draftcheckpoint_no_update",
        "draftcheckpoint_no_delete",
    ),
}
_RUNNER_DATABASES: dict[str, Path] = {}


def register_runner_database(
    alias: str, name: str, *, worker_id: int | None = None
) -> None:
    path = Path(name).resolve()
    if path.parent != Path(tempfile.gettempdir()).resolve() or not re.fullmatch(
        r"draftforge-test-(?:\d+-[0-9a-f]{16}|keepdb)\.sqlite3", path.name
    ):
        raise RuntimeError(
            "Immutable teardown requires a runner-owned disposable SQLite database."
        )
    if worker_id is not None:
        if worker_id < 1:
            raise RuntimeError("Invalid test worker identity.")
        path = path.with_name(f"{path.stem}_{worker_id}{path.suffix}")
    _RUNNER_DATABASES[alias] = path


def validate_test_connection(alias: str) -> BaseDatabaseWrapper:
    root = _RUNNER_DATABASES.get(alias)
    if root is None or alias not in connections:
        raise RuntimeError("Database alias is not owned by this test runner.")
    connection = connections[alias]
    path = Path(str(connection.settings_dict["NAME"])).resolve()
    if connection.vendor != "sqlite" or path != root:
        raise RuntimeError("Refusing immutable teardown on a non-test database.")
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA database_list")
        actual = next(
            (
                Path(row[2]).resolve()
                for row in cursor.fetchall()
                if row[1] == "main" and row[2]
            ),
            None,
        )
    if actual != path:
        raise RuntimeError("The open database is not the runner-owned test schema.")
    return connection


@contextmanager
def suspend_immutable_triggers(aliases: Sequence[str]) -> Iterator[None]:
    # The triggers exist only on SQLite (tournament 0004 refuses other vendors).
    connections_to_flush = [
        validate_test_connection(alias)
        for alias in aliases
        if connections[alias].vendor == "sqlite"
    ]
    suspended: list[tuple[BaseDatabaseWrapper, str]] = []
    try:
        for connection in connections_to_flush:
            with connection.cursor() as cursor:
                for table, names in IMMUTABLE_TRIGGERS.items():
                    cursor.execute(
                        "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name=%s AND name IN ("
                        + ", ".join(["%s"] * len(names))
                        + ") ORDER BY name",
                        [table, *names],
                    )
                    for name, definition in cursor.fetchall():
                        cursor.execute(
                            f"DROP TRIGGER {connection.ops.quote_name(name)}"
                        )
                        suspended.append((connection, definition))
        yield
    finally:
        for connection, definition in suspended:
            with connection.cursor() as cursor:
                cursor.execute(definition)
