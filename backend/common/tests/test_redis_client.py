from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from common import redis_client
from common.redis_client import get_redis_client, set_client_for_tests

UNUSED_DB = 15


class RedisClientRegistryTests(SimpleTestCase):
    constructor: mock.MagicMock

    def setUp(self) -> None:
        self.enterContext(mock.patch.dict(redis_client._clients, clear=True))
        self.constructor = self.enterContext(
            mock.patch.object(redis_client.redis, "Redis")
        )

    def test_canonical_home(self) -> None:
        self.assertEqual(get_redis_client.__module__, "common.redis_client")
        self.assertEqual(set_client_for_tests.__module__, "common.redis_client")

    def test_same_database_reuses_client(self) -> None:
        first = get_redis_client(15)

        self.assertIs(get_redis_client(15), first)
        self.assertIs(first, self.constructor.return_value)
        self.constructor.assert_called_once()

    def test_different_databases_are_independent(self) -> None:
        first, second = object(), object()
        self.constructor.side_effect = [first, second]

        self.assertIs(get_redis_client(2), first)
        self.assertIs(get_redis_client(15), second)
        self.assertIs(get_redis_client(2), first)
        self.assertIs(get_redis_client(15), second)
        self.assertEqual(self.constructor.call_count, 2)

    def test_constructor_configuration(self) -> None:
        with self.settings(REDIS_HOST="redis-unit"):
            get_redis_client(15)

        self.constructor.assert_called_once_with(
            host="redis-unit",
            port=6379,
            db=15,
            decode_responses=True,
            socket_timeout=2,
            socket_connect_timeout=2,
        )

    def test_missing_host_defaults_to_localhost(self) -> None:
        with mock.patch.object(redis_client, "settings", SimpleNamespace()):
            get_redis_client(15)
        self.assertEqual(self.constructor.call_args.kwargs["host"], "localhost")

        with self.settings(REDIS_HOST=""):
            get_redis_client(2)
        self.assertEqual(self.constructor.call_args.kwargs["host"], "")

    def test_injection_defaults_to_db_two(self) -> None:
        first, second = object(), object()
        set_client_for_tests(first)
        set_client_for_tests(second, db=15)

        self.assertIs(get_redis_client(), first)
        self.assertIs(get_redis_client(15), second)
        self.constructor.assert_not_called()

    def test_eviction_only_removes_requested_database(self) -> None:
        first, second = mock.Mock(), mock.Mock()
        set_client_for_tests(first)
        set_client_for_tests(second, db=15)
        set_client_for_tests(None, db=15)
        set_client_for_tests(None, db=15)

        self.assertIs(get_redis_client(), first)
        self.constructor.assert_not_called()
        first.close.assert_not_called()
        second.close.assert_not_called()

        replacement = get_redis_client(15)
        self.assertIs(replacement, self.constructor.return_value)
        self.assertIsNot(replacement, second)
        self.assertIs(get_redis_client(), first)
        self.constructor.assert_called_once()
        self.assertEqual(self.constructor.call_args.kwargs["db"], 15)
        first.close.assert_not_called()
        second.close.assert_not_called()

    def test_settings_change_does_not_replace_cached_client(self) -> None:
        first, second = object(), object()
        self.constructor.side_effect = [first, second]
        with self.settings(REDIS_HOST="first-host"):
            self.assertIs(get_redis_client(2), first)
        with self.settings(REDIS_HOST="second-host"):
            self.assertIs(get_redis_client(2), first)
            self.assertIs(get_redis_client(15), second)

        self.assertEqual(self.constructor.call_count, 2)
        self.assertEqual(
            self.constructor.call_args_list[0].kwargs["host"], "first-host"
        )
        self.assertEqual(
            self.constructor.call_args_list[1].kwargs["host"], "second-host"
        )

    def test_construction_is_lazy(self) -> None:
        self.constructor.assert_not_called()
        set_client_for_tests(None)
        self.constructor.assert_not_called()

        client = get_redis_client()

        self.assertIs(client, self.constructor.return_value)
        self.constructor.assert_called_once()
        self.assertEqual(self.constructor.call_args.kwargs["db"], 2)


class RedisClientTimeoutTests(SimpleTestCase):
    def tearDown(self) -> None:
        set_client_for_tests(None, db=UNUSED_DB)

    def test_client_times_out_instead_of_blocking(self) -> None:
        set_client_for_tests(None, db=UNUSED_DB)
        kwargs = get_redis_client(UNUSED_DB).connection_pool.connection_kwargs
        self.assertEqual(kwargs["socket_timeout"], 2)
        self.assertEqual(kwargs["socket_connect_timeout"], 2)
