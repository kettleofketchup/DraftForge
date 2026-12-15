import re
import tempfile
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.backends.sqlite3.creation import DatabaseCreation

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
# None marks an in-memory test DB, which cannot be a live database.
_RUNNER_DATABASES: dict[str, Path | None] = {}
_GENERATED_NAME = re.compile(r"draftforge-test-(?:\d+-[0-9a-f]{16}|keepdb)\.sqlite3")


def _is_generated(path: Path) -> bool:
    return path.parent == Path(tempfile.gettempdir()).resolve() and bool(
        _GENERATED_NAME.fullmatch(path.name)
    )


def _is_declared_test_name(
    alias: str, path: Path, live_names: Iterable[str | Path]
) -> bool:
    """An explicit TEST NAME the parent runner registered, or one outside a
    non-empty set of the aliases' live database files."""
    if _RUNNER_DATABASES.get(alias) == path:
        return True
    live = {
        Path(name).resolve()
        for name in live_names
        if name and not DatabaseCreation.is_in_memory_db(name)
    }
    return bool(live) and path not in live


def register_runner_database(
    alias: str,
    name: str | Path,
    *,
    live_names: Iterable[str | Path] = (),
    worker_id: int | None = None,
) -> None:
    """Mark `name`, the alias's TEST NAME, as a disposable DB immutable teardown may flush.

    `live_names` are the aliases' non-test NAMEs; an explicit TEST NAME must not be one.
    """
    if worker_id is not None and worker_id < 1:
        raise RuntimeError("Invalid test worker identity.")
    if DatabaseCreation.is_in_memory_db(name):
        _RUNNER_DATABASES[alias] = None
        return
    path = Path(name).resolve()
    if not (_is_generated(path) or _is_declared_test_name(alias, path, live_names)):
        raise RuntimeError(
            "Immutable teardown requires a runner-owned disposable SQLite database."
        )
    if worker_id is not None:
        path = path.with_name(f"{path.stem}_{worker_id}{path.suffix}")
    _RUNNER_DATABASES[alias] = path


def _main_database_file(connection: BaseDatabaseWrapper) -> str:
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA database_list")
        return next((row[2] for row in cursor.fetchall() if row[1] == "main"), "")


def validate_test_connection(alias: str) -> BaseDatabaseWrapper:
    if alias not in _RUNNER_DATABASES or alias not in connections:
        raise RuntimeError("Database alias is not owned by this test runner.")
    root = _RUNNER_DATABASES[alias]
    connection = connections[alias]
    name = connection.settings_dict["NAME"]
    if connection.vendor != "sqlite":
        raise RuntimeError("Refusing immutable teardown on a non-test database.")
    if root is None:
        if not DatabaseCreation.is_in_memory_db(name) or _main_database_file(
            connection
        ):
            raise RuntimeError("Refusing immutable teardown on a non-test database.")
        return connection
    path = Path(str(name)).resolve()
    if path != root:
        raise RuntimeError("Refusing immutable teardown on a non-test database.")
    actual = _main_database_file(connection)
    if not actual or Path(actual).resolve() != path:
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
