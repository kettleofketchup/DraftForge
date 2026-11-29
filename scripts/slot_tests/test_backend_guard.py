"""The session guard that slot tests leave the real backend/ alone."""

from scripts.slot_tests._helpers import unexpected_backend_entries

BEFORE = {"manage.py", "test.db.sqlite3", "dev.db.sqlite3"}


def test_sidecars_of_existing_dbs_are_ignored() -> None:
    after = BEFORE | {
        "test.db.sqlite3-wal",
        "test.db.sqlite3-shm",
        "dev.db.sqlite3-journal",
    }
    assert unexpected_backend_entries(BEFORE, after) == set()


def test_new_files_are_reported() -> None:
    after = BEFORE | {"stray.txt", "media"}
    assert unexpected_backend_entries(BEFORE, after) == {"stray.txt", "media"}


def test_a_new_db_and_its_sidecars_are_reported() -> None:
    after = BEFORE | {"other.db.sqlite3", "other.db.sqlite3-wal"}
    assert unexpected_backend_entries(BEFORE, after) == {
        "other.db.sqlite3",
        "other.db.sqlite3-wal",
    }


def test_sidecar_like_names_of_non_dbs_are_reported() -> None:
    after = BEFORE | {"manage.py-wal", "notes-shm"}
    assert unexpected_backend_entries(BEFORE, after) == {"manage.py-wal", "notes-shm"}
