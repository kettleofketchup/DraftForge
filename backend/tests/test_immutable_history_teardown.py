import tempfile
import unittest
from pathlib import Path
from unittest import mock

from django.db import IntegrityError, connection, transaction
from django.db.utils import ConnectionHandler
from django.test import SimpleTestCase, TransactionTestCase

import conftest
from backend.test_runner import flush_run_cache_after_transaction_tests
from tests.immutable_history import (
    register_runner_database,
    suspend_immutable_triggers,
    validate_test_connection,
)
from tournament.models import Team, TeamState


def insert_state(identity: int) -> TeamState:
    team = Team.objects.create(pk=identity, name="Teardown")
    return TeamState.objects.get(team_identity_id=team.pk)


def assert_protected(case: unittest.TestCase) -> None:
    for sql in (
        "UPDATE tournament_teamstate SET revision=2",
        "DELETE FROM tournament_teamstate",
    ):
        with case.assertRaises(IntegrityError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(sql)


def sqlite_connections(
    alias: str, settings_dict: dict[str, object]
) -> ConnectionHandler:
    memory = {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}
    return ConnectionHandler(
        {
            "default": memory,
            alias: {"ENGINE": "django.db.backends.sqlite3", **settings_dict},
        }
    )


def ordered_transaction_bodies(case: unittest.TestCase) -> None:
    class First(TransactionTestCase):
        def runTest(self) -> None:
            insert_state(100)
            assert_protected(self)

    class Second(TransactionTestCase):
        def runTest(self) -> None:
            self.assertFalse(TeamState.objects.exists())
            insert_state(200)
            assert_protected(self)

    class Enforcement(TransactionTestCase):
        def runTest(self) -> None:
            self.assertFalse(TeamState.objects.exists())
            insert_state(300)
            assert_protected(self)

    result = unittest.TestResult()
    unittest.TestSuite([First(), Second(), Enforcement()]).run(result)
    case.assertEqual(result.errors, [])
    case.assertEqual(result.failures, [])
    case.assertEqual(result.testsRun, 3)


class ImmutableTeardownBackendTests(SimpleTestCase):
    def test_postgres_never_opens_a_trigger_suspension_cursor(self) -> None:
        postgres = mock.Mock(
            vendor="postgresql", settings_dict={"NAME": "test_df_pgtest"}
        )
        postgres.cursor.side_effect = AssertionError(
            "Must not alter PostgreSQL triggers"
        )
        with mock.patch("tests.immutable_history.connections", {"default": postgres}):
            with suspend_immutable_triggers(["default"]):
                pass

    def test_sqlite_without_runner_ownership_still_refuses_suspension(self) -> None:
        sqlite = mock.Mock(vendor="sqlite")
        with mock.patch("tests.immutable_history.connections", {"unowned": sqlite}):
            with self.assertRaisesRegex(RuntimeError, "not owned"):
                with suspend_immutable_triggers(["unowned"]):
                    self.fail("Unowned SQLite must not reach teardown")


class ImmutableTeardownSequenceOne(SimpleTestCase):
    databases = {"default"}

    def test_explicit_ordered_bodies_flush_and_restore(self) -> None:
        ordered_transaction_bodies(self)


class ImmutableTeardownSequenceTwo(SimpleTestCase):
    databases = {"default"}

    def test_independent_worker_ordered_bodies_flush_and_restore(self) -> None:
        ordered_transaction_bodies(self)


class ImmutableTeardownTests(TransactionTestCase):
    def test_flush_exception_restores_exact_definitions_and_unrelated_trigger(
        self,
    ) -> None:
        insert_state(400)
        with connection.cursor() as cursor:
            cursor.execute(
                "CREATE TRIGGER unrelated_history_trigger AFTER INSERT ON tournament_teamstate BEGIN SELECT 1; END"
            )
            cursor.execute(
                "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='tournament_teamstate' ORDER BY name"
            )
            before = cursor.fetchall()
        try:
            with self.assertRaisesRegex(RuntimeError, "flush failed"):
                with suspend_immutable_triggers(["default"]):
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='tournament_teamstate'"
                        )
                        self.assertEqual(
                            cursor.fetchall(), [("unrelated_history_trigger",)]
                        )
                    raise RuntimeError("flush failed")
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='tournament_teamstate' ORDER BY name"
                )
                self.assertEqual(cursor.fetchall(), before)
            assert_protected(self)
        finally:
            with connection.cursor() as cursor:
                cursor.execute("DROP TRIGGER unrelated_history_trigger")

    def test_runner_flush_failure_restores_guards_and_cleans_cache(self) -> None:
        insert_state(500)
        probe = TransactionTestCase()
        probe.databases = {"default"}
        with (
            mock.patch(
                "django.test.testcases.call_command",
                side_effect=RuntimeError("flush failed"),
            ),
            mock.patch("backend.test_runner.flush_run_cache") as flush_cache,
            mock.patch("backend.test_runner.cacheops_settings.CACHEOPS_ENABLED", True),
            self.settings(REDIS_KEY_NAMESPACE="immutable-teardown-proof"),
        ):
            with self.assertRaisesRegex(RuntimeError, "flush failed"):
                TransactionTestCase._fixture_teardown(probe)
            flush_cache.assert_called_once_with()
        assert_protected(self)

    def test_cache_cleanup_failure_restores_guards(self) -> None:
        probe = TransactionTestCase()
        probe.databases = {"default"}
        with (
            mock.patch("django.test.testcases.call_command"),
            mock.patch(
                "backend.test_runner.flush_run_cache",
                side_effect=RuntimeError("cache failed"),
            ),
            mock.patch("backend.test_runner.cacheops_settings.CACHEOPS_ENABLED", True),
            self.settings(REDIS_KEY_NAMESPACE="immutable-teardown-proof"),
        ):
            with self.assertRaisesRegex(RuntimeError, "cache failed"):
                TransactionTestCase._fixture_teardown(probe)
        insert_state(600)
        assert_protected(self)

    def test_installation_is_idempotent(self) -> None:
        original = TransactionTestCase._fixture_teardown
        flush_run_cache_after_transaction_tests()
        flush_run_cache_after_transaction_tests()
        self.assertIs(original, TransactionTestCase._fixture_teardown)

    def test_stack_unknown_alias_and_non_test_paths_are_rejected(self) -> None:
        validate_test_connection("default")
        with self.assertRaises(RuntimeError):
            validate_test_connection("not_a_runner_alias")
        for path in (
            "/app/backend/test.db.sqlite3",
            "/tmp/draftforge-test-forged.sqlite3",
            ":memory:",
            str(Path.cwd() / "prod.db.sqlite3"),
        ):
            with (
                self.subTest(path=path),
                mock.patch.dict(connection.settings_dict, {"NAME": path}),
                self.assertRaises(RuntimeError),
            ):
                validate_test_connection("default")


class ExplicitTestDatabaseTests(SimpleTestCase):
    """Aliases with an explicit TEST NAME are torn down like runner-generated ones."""

    # pytest-django blocks every connection unless the case declares a database.
    databases = {"default"}

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.live = self.dir / "live.sqlite3"
        self.explicit = self.dir / "explicit.sqlite3"
        registry = mock.patch.dict(
            "tests.immutable_history._RUNNER_DATABASES", clear=True
        )
        registry.start()
        self.addCleanup(registry.stop)

    def _connections(self, name: str) -> ConnectionHandler:
        handler = sqlite_connections(
            "explicit", {"NAME": name, "TEST": {"NAME": str(self.explicit)}}
        )
        self.addCleanup(handler.close_all)
        patcher = mock.patch("tests.immutable_history.connections", handler)
        patcher.start()
        self.addCleanup(patcher.stop)
        return handler

    def test_explicit_test_name_validates(self) -> None:
        handler = self._connections(str(self.explicit))
        register_runner_database("explicit", str(self.explicit), live_names=[self.live])
        self.assertIs(validate_test_connection("explicit"), handler["explicit"])
        with suspend_immutable_triggers(["explicit"]):
            pass

    def test_worker_clone_of_registered_explicit_name_validates(self) -> None:
        clone = self.dir / "explicit_2.sqlite3"
        handler = self._connections(str(clone))
        register_runner_database("explicit", str(self.explicit), live_names=[self.live])
        register_runner_database("explicit", str(self.explicit), worker_id=2)
        self.assertIs(validate_test_connection("explicit"), handler["explicit"])

    def test_explicit_name_of_a_live_database_is_rejected(self) -> None:
        for live_names in ([self.explicit], [str(self.live), str(self.explicit)], []):
            with self.subTest(live_names=live_names), self.assertRaises(RuntimeError):
                register_runner_database(
                    "explicit", str(self.explicit), live_names=live_names
                )

    def test_explicit_registration_does_not_cover_other_paths(self) -> None:
        self._connections(str(self.live))
        register_runner_database("explicit", str(self.explicit), live_names=[self.live])
        with self.assertRaises(RuntimeError):
            validate_test_connection("explicit")

    def test_in_memory_test_name_validates(self) -> None:
        handler = sqlite_connections(
            "memory",
            {
                "NAME": "file:memorydb_memory?mode=memory&cache=shared",
                "TEST": {"NAME": ":memory:"},
            },
        )
        self.addCleanup(handler.close_all)
        with mock.patch("tests.immutable_history.connections", handler):
            register_runner_database("memory", ":memory:")
            register_runner_database("memory", ":memory:", worker_id=1)
            self.assertIs(validate_test_connection("memory"), handler["memory"])
            with (
                mock.patch.dict(
                    handler["memory"].settings_dict, {"NAME": str(self.live)}
                ),
                self.assertRaises(RuntimeError),
            ):
                validate_test_connection("memory")


class PytestSessionTeardownTests(SimpleTestCase):
    """pytest-django runs TransactionTestCase flushes through the same safe teardown."""

    def test_session_start_installs_immutable_teardown(self) -> None:
        def unpatched(self: TransactionTestCase) -> None:
            pass

        with mock.patch.object(TransactionTestCase, "_fixture_teardown", unpatched):
            conftest.pytest_sessionstart(mock.Mock())
            installed = TransactionTestCase._fixture_teardown
            self.assertIsNot(installed, unpatched)
            self.assertTrue(getattr(installed, "flushes_run_cache", False))
