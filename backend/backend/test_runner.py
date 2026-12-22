import contextvars
import copy
import faulthandler
import multiprocessing
import os
import pickle
import secrets
import signal
import sys
import tempfile
import threading
import time
import unittest
from multiprocessing.reduction import ForkingPickler
from multiprocessing.sharedctypes import Synchronized
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import django
import django.test.runner as django_runner
import redis
import requests
from cacheops.conf import settings as cacheops_settings
from django.conf import settings
from django.core.signals import setting_changed
from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper
from django.test import TransactionTestCase
from django.test.runner import (
    DiscoverRunner,
    ParallelTestSuite,
    RemoteTestResult,
    RemoteTestRunner,
)
from django.test.utils import override_settings, setup_test_environment
from requests.adapters import HTTPAdapter

from backend.settings import test_process_namespace
from common.internal_client import transport
from config.dota_lobby import DotaLobbyConfig
from tests.cache import flush_run_cache
from tests.immutable_history import register_runner_database, suspend_immutable_triggers

BACKEND_DIR: str = str(Path(__file__).resolve().parent.parent)

DOTA_LOBBY_ENV_PREFIX = "DOTA_LOBBY_"

TEST_DB_PREFIX = "draftforge-test-"
TEST_DB_SUFFIX = ".sqlite3"
KEEPDB_TEST_DB_NAME = f"{TEST_DB_PREFIX}keepdb{TEST_DB_SUFFIX}"
STALE_TEST_DB_SECONDS = 24 * 60 * 60
HANG_DUMP_ENV = "DF_TEST_HANG_DUMP_SECONDS"


def reduce_context(
    _context: contextvars.Context,
) -> tuple[Callable[[], contextvars.Context], tuple[()]]:
    """IsolatedAsyncioTestCase keeps a Context, which --parallel must pickle to a worker."""
    return contextvars.copy_context, ()


ForkingPickler.register(contextvars.Context, reduce_context)


def default_dota_lobby_settings() -> dict[str, Any]:
    """The DOTA_LOBBY_* settings of an environment that sets none of them."""
    config = DotaLobbyConfig.from_env({})
    return {
        "DOTA_LOBBY_ENABLED": config.enabled,
        "DOTA_LOBBY_URL": config.url,
        "DOTA_LOBBY_API_KEY": config.api_key,
        "DOTA_LOBBY_WEBHOOK_SECRETS": config.webhook_secrets,
        "DOTA_LOBBY_TIMEOUT_SECONDS": config.timeout_seconds,
        "DOTA_LOBBY_REF_PREFIX": config.ref_prefix,
        "DOTA_LOBBY_WEBHOOK_TOLERANCE_SECONDS": config.webhook_tolerance_seconds,
        "DOTA_LOBBY_REGION": config.region,
    }


def isolated_db_dir() -> Path:
    return Path(tempfile.gettempdir())


def isolated_db_name(keepdb: bool = False) -> str:
    """A test DB file under the temp dir, unique per run unless keepdb wants it back.

    A file, not Django's default in-memory shared-cache DB: consumer DB calls run on
    pool threads with their own connections, and shared cache fails a read of a table
    another connection is writing with "database table is locked" instead of waiting.
    """
    if keepdb:
        return str(isolated_db_dir() / KEEPDB_TEST_DB_NAME)
    token = f"{os.getpid()}-{secrets.token_hex(8)}"
    return str(isolated_db_dir() / f"{TEST_DB_PREFIX}{token}{TEST_DB_SUFFIX}")


def isolated_db_files(name: str) -> list[Path]:
    """The DB, its parallel clones (`<root>_<n>.sqlite3`) and their WAL sidecars."""
    root = Path(name)
    stem = root.name.removesuffix(TEST_DB_SUFFIX)
    return sorted(
        path
        for path in root.parent.glob(f"{stem}*")
        if path.name.startswith((f"{stem}{TEST_DB_SUFFIX}", f"{stem}_"))
    )


def remove_isolated_db_files(name: str) -> None:
    for path in isolated_db_files(name):
        path.unlink(missing_ok=True)


def remove_stale_isolated_dbs(max_age_seconds: float = STALE_TEST_DB_SECONDS) -> None:
    """Delete files a killed run left behind; a live run touches its files far more often."""
    cutoff = time.time() - max_age_seconds
    for path in isolated_db_dir().glob(f"{TEST_DB_PREFIX}*"):
        if path.name.startswith(KEEPDB_TEST_DB_NAME):
            continue
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
        except OSError:
            continue


def uses_file_test_db(connection: BaseDatabaseWrapper) -> bool:
    return connection.vendor == "sqlite" and not connection.creation.is_in_memory_db(
        connection.settings_dict["NAME"] or ":memory:"
    )


def assign_isolated_db_names(keepdb: bool) -> list[str]:
    """Point every SQLite alias without an explicit TEST NAME at a temp file.

    Every SQLite test DB, explicit or not, is registered for immutable teardown.
    """
    sqlite = [
        connection
        for connection in connections.all(initialized_only=False)
        if connection.vendor == "sqlite"
    ]
    live_names = [connection.settings_dict["NAME"] for connection in sqlite]
    names: list[str] = []
    for connection in sqlite:
        test_settings = connection.settings_dict["TEST"]
        if not test_settings.get("NAME"):
            test_settings["NAME"] = isolated_db_name(keepdb)
            names.append(test_settings["NAME"])
        register_runner_database(
            connection.alias, test_settings["NAME"], live_names=live_names
        )
    return names


def setup_worker_connection(connection: BaseDatabaseWrapper, worker_id: int) -> None:
    """Django's sqlite spawn path assumes an in-memory source DB.

    For a file DB it opens `<alias>_<n>.sqlite3` relative to the cwd, which does not
    exist, and would move the worker onto a shared-cache in-memory DB anyway. Point
    the worker at its file clone instead, as the fork path does.
    """
    if multiprocessing.get_start_method() == "spawn" and uses_file_test_db(connection):
        connection.settings_dict.update(
            connection.creation.get_test_db_clone_settings(str(worker_id))
        )
        connection.close()
        return
    connection.creation.setup_worker_connection(worker_id)


def isolate_worker_redis_namespace() -> None:
    """Give this worker its own Redis namespace and cacheops prefix.

    Settings computes the namespace at import, so fork workers inherit the
    parent's. Each worker writes its own DB clone with the same PKs, so a
    shared cacheops prefix serves one worker's cached rows to another.
    """
    old: str = settings.REDIS_KEY_NAMESPACE
    if not old:
        return
    new = test_process_namespace()
    cacheops_prefix = settings.CACHEOPS_PREFIX(None).removesuffix(old) + new
    changes: dict[str, Any] = {
        "REDIS_KEY_NAMESPACE": new,
        "CACHEOPS_PREFIX": lambda _query: cacheops_prefix,
    }
    cache_settings = copy.deepcopy(settings.CACHES)
    if "KEY_PREFIX" in cache_settings["default"]:
        cache_settings["default"]["KEY_PREFIX"] = new
        changes["CACHES"] = cache_settings
    layer_settings = copy.deepcopy(settings.CHANNEL_LAYERS)
    if "prefix" in layer_settings["default"].get("CONFIG", {}):
        layer_settings["default"]["CONFIG"]["prefix"] = f"asgi:{new}"
        changes["CHANNEL_LAYERS"] = layer_settings
    for name, value in changes.items():
        setattr(settings, name, value)
        setting_changed.send(sender=None, setting=name, value=value, enter=True)


def _dump_hung_stacks(seconds: float) -> None:
    sys.stderr.write(f"hang watchdog: still running after {seconds:g}s\n")
    sys.stderr.flush()
    faulthandler.dump_traceback(all_threads=True)


def install_hang_diagnostics() -> None:
    """SIGUSR1 dumps every thread's stack; DF_TEST_HANG_DUMP_SECONDS adds a one-shot dump.

    Each process installs its own: fork drops the watchdog thread, spawn drops both.
    Not faulthandler.dump_traceback_later: a worker forked while it is armed hangs
    re-arming it.
    """
    faulthandler.register(signal.SIGUSR1, all_threads=True)
    seconds = float(os.environ.get(HANG_DUMP_ENV) or 0)
    if seconds > 0:
        watchdog = threading.Timer(seconds, _dump_hung_stacks, args=(seconds,))
        watchdog.daemon = True
        watchdog.start()


class UnpatchedInternalAPICall(AssertionError):
    """A test sent a real request to the internal API; patch the internal_client call."""


def block_internal_api_calls() -> None:
    """Fail any request to the configured internal API host.

    Unit tests run beside a test stack whose backend answers at that host, so an
    unpatched internal_client call writes to the stack's DB, or fails on DNS
    elsewhere, and transport swallows either. Not a RequestException, so it reaches
    the test. Live-server tests point transport at their own host and pass.
    """
    send = HTTPAdapter.send
    if getattr(send, "blocks_internal_api", False):
        return
    hosts = frozenset(
        urlsplit(url).netloc
        for url in (transport.INTERNAL_API_URL, transport.API_BASE_URL)
    )

    def guarded_send(
        self: HTTPAdapter, request: requests.PreparedRequest, *args: Any, **kwargs: Any
    ) -> requests.Response:
        if urlsplit(request.url).netloc in hosts:
            raise UnpatchedInternalAPICall(
                f"unpatched internal API call: {request.method} {request.url}"
            )
        return send(self, request, *args, **kwargs)

    guarded_send.blocks_internal_api = True  # type: ignore[attr-defined]
    HTTPAdapter.send = guarded_send  # type: ignore[method-assign]


class SharedRedisFlush(AssertionError):
    """A test flushed the Redis DB every parallel worker shares; delete its own keys."""


def block_redis_flushes() -> None:
    """Fail FLUSHDB/FLUSHALL, which wipe every worker's cache keys mid-test.

    django-redis cache.clear() and cacheops invalidate_all() both FLUSHDB. Tests
    clear a LocMem cache or call tests.cache.flush_run_cache() instead.
    """
    if getattr(redis.Redis.flushdb, "blocks_shared_flush", False):
        return

    def refuse(self: redis.Redis, *args: Any, **kwargs: Any) -> None:
        raise SharedRedisFlush(
            "FLUSHDB/FLUSHALL in a test run wipes every parallel worker's cache; "
            "override CACHES with LocMem or use tests.cache.flush_run_cache()"
        )

    refuse.blocks_shared_flush = True  # type: ignore[attr-defined]
    redis.Redis.flushdb = refuse  # type: ignore[method-assign]
    redis.Redis.flushall = refuse  # type: ignore[method-assign]


def flush_run_cache_after_transaction_tests() -> None:
    """Drop this run's cache keys whenever a TransactionTestCase flushes the DB.

    The flush deletes rows behind cacheops' back. Primary keys come back
    (reset_sequences, tables a migration test rebuilds), so a later test would
    read the deleted rows from the cache.
    """
    teardown = TransactionTestCase._fixture_teardown
    if getattr(teardown, "flushes_run_cache", False):
        return

    def _fixture_teardown(self: TransactionTestCase) -> None:
        try:
            with suspend_immutable_triggers(
                self._databases_names(include_mirrors=False)
            ):
                teardown(self)
        finally:
            if cacheops_settings.CACHEOPS_ENABLED and settings.REDIS_KEY_NAMESPACE:
                try:
                    flush_run_cache()
                except redis.exceptions.ConnectionError:
                    pass

    _fixture_teardown.flushes_run_cache = True  # type: ignore[attr-defined]
    TransactionTestCase._fixture_teardown = _fixture_teardown  # type: ignore[method-assign]


def init_worker(
    counter: Synchronized,
    initial_settings: dict[str, dict[str, Any]] | None = None,
    serialized_contents: dict[str, str] | None = None,
    process_setup: Callable[..., None] | None = None,
    process_setup_args: tuple[Any, ...] | None = None,
    debug_mode: bool | None = None,
    used_aliases: set[str] | None = None,
) -> None:
    """django.test.runner._init_worker, routing sqlite through setup_worker_connection."""
    with counter.get_lock():
        counter.value += 1
        django_runner._worker_id = counter.value
    worker_id: int = django_runner._worker_id
    install_hang_diagnostics()

    start_method = multiprocessing.get_start_method()
    if start_method == "spawn":
        if process_setup and callable(process_setup):
            process_setup(*(process_setup_args or ()))
        django.setup()
        setup_test_environment(debug=debug_mode)
        flush_run_cache_after_transaction_tests()
        block_internal_api_calls()
        block_redis_flushes()
    isolate_worker_redis_namespace()

    aliases = list(used_aliases if used_aliases is not None else connections)
    # Before the spawn update below these are the settings' live DBs, not the test DBs.
    live_names = (
        [connections[alias].settings_dict["NAME"] for alias in aliases]
        if start_method == "spawn"
        else []
    )
    for alias in aliases:
        connection = connections[alias]
        if start_method == "spawn":
            assert initial_settings is not None and serialized_contents is not None
            connection.settings_dict.update(initial_settings[alias])
            if value := serialized_contents.get(alias):
                connection._test_serialized_contents = value
        if connection.vendor == "sqlite":
            register_runner_database(
                alias,
                connection.settings_dict["TEST"]["NAME"],
                live_names=live_names,
                worker_id=worker_id,
            )
        setup_worker_connection(connection, worker_id)


def checkpoint_before_clone(connection: BaseDatabaseWrapper) -> None:
    """Checkpoint the WAL (settings.py enables it) before Django clones the DB by file
    copy, or --parallel clones miss migrations not yet checkpointed."""
    clone_test_db = connection.creation.clone_test_db

    def checkpointed_clone_test_db(*args: Any, **kwargs: Any) -> None:
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        clone_test_db(*args, **kwargs)

    connection.creation.clone_test_db = checkpointed_clone_test_db


class BackendRemoteTestResult(RemoteTestResult):
    def addSubTest(
        self, test: unittest.TestCase, subtest: unittest.TestCase, err: Any
    ) -> None:
        """Send a failed subtest with the test case as it was when it failed.

        Django pickles a running SimpleTestCase without its unpicklable attributes,
        but a finished one in full, and the worker pickles its events only after
        the test ends. A mock kept on self then loses the whole batch, and with it
        the failing test's name.
        """
        if err is not None:
            try:
                frozen = pickle.loads(pickle.dumps(subtest.test_case))  # type: ignore[attr-defined]
            except Exception:
                pass  # Django's own picklability check reports it
            else:
                subtest = copy.copy(subtest)
                subtest.test_case = frozen  # type: ignore[attr-defined]
        super().addSubTest(test, subtest, err)


class BackendRemoteTestRunner(RemoteTestRunner):
    resultclass = BackendRemoteTestResult


class BackendParallelTestSuite(ParallelTestSuite):
    init_worker = init_worker
    runner_class = BackendRemoteTestRunner


class BackendDiscoverRunner(DiscoverRunner):
    """Anchor discovery at backend/ so modules import as `app.tests...`.

    backend/ and the repo root both hold an __init__.py, so unittest would
    otherwise walk the top-level directory up past backend/.

    The test stack turns dota_lobby on for Playwright (docker/.env.test), and
    the unit tests run in that stack. They start from the defaults instead,
    lobbies off and no service URL, and turn them on per test
    (lobby.tests.helpers.lobby_settings). The DOTA_LOBBY_* variables are also
    taken out of the environment, which DotaLobbyClient reads, before any
    parallel worker starts.

    SQLite test DBs are files under the temp dir (see isolated_db_name), removed with
    their clones and WAL sidecars on teardown.
    """

    parallel_test_suite = BackendParallelTestSuite

    def __init__(self, *args: Any, top_level: str | None = None, **kwargs: Any) -> None:
        super().__init__(*args, top_level=top_level or BACKEND_DIR, **kwargs)
        self._dota_lobby_env: dict[str, str] = {}
        self._dota_lobby_settings: override_settings | None = None
        self._test_db_names: list[str] = []

    def setup_test_environment(self, **kwargs: Any) -> None:
        super().setup_test_environment(**kwargs)
        install_hang_diagnostics()
        flush_run_cache_after_transaction_tests()
        block_internal_api_calls()
        block_redis_flushes()
        self._dota_lobby_env = {
            key: os.environ.pop(key)
            for key in list(os.environ)
            if key.startswith(DOTA_LOBBY_ENV_PREFIX)
        }
        self._dota_lobby_settings = override_settings(**default_dota_lobby_settings())
        self._dota_lobby_settings.enable()

    def teardown_test_environment(self, **kwargs: Any) -> None:
        if self._dota_lobby_settings is not None:
            self._dota_lobby_settings.disable()
            self._dota_lobby_settings = None
        os.environ.update(self._dota_lobby_env)
        self._dota_lobby_env = {}
        super().teardown_test_environment(**kwargs)

    def setup_databases(self, **kwargs: Any) -> list[tuple[Any, str, bool]]:
        remove_stale_isolated_dbs()
        self._test_db_names = assign_isolated_db_names(self.keepdb)
        for connection in connections.all(initialized_only=False):
            if connection.vendor == "sqlite":
                checkpoint_before_clone(connection)
        try:
            return super().setup_databases(**kwargs)
        except BaseException:
            self._remove_test_db_files()
            raise

    def teardown_databases(
        self, old_config: list[tuple[Any, str, bool]], **kwargs: Any
    ) -> None:
        try:
            super().teardown_databases(old_config, **kwargs)
        finally:
            self._remove_test_db_files()

    def _remove_test_db_files(self) -> None:
        if not self.keepdb:
            for name in self._test_db_names:
                remove_isolated_db_files(name)
        self._test_db_names = []
