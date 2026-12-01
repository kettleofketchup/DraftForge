from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from common import redis_keys
from common.redis_keys import namespaced_key


class RedisKeyTests(SimpleTestCase):
    def test_canonical_home(self) -> None:
        self.assertEqual(namespaced_key.__module__, "common.redis_keys")

    def test_prefix_matrix(self) -> None:
        cases: list[tuple[str, str, str]] = [
            ("", "", "draft:7:lock"),
            ("prod:", "", "prod:draft:7:lock"),
            ("", "run:", "run:draft:7:lock"),
            ("prod:", "run:", "prod:run:draft:7:lock"),
        ]
        for scope, namespace, expected in cases:
            with self.subTest(scope=scope, namespace=namespace):
                with self.settings(
                    REDIS_KEY_SCOPE=scope, REDIS_KEY_NAMESPACE=namespace
                ):
                    self.assertEqual(namespaced_key("draft:7:lock"), expected)

    def test_no_inserted_separators(self) -> None:
        with self.settings(REDIS_KEY_SCOPE="A", REDIS_KEY_NAMESPACE="B"):
            self.assertEqual(namespaced_key(":x"), "AB:x")
            self.assertEqual(namespaced_key(""), "AB")

    def test_successive_overrides_are_read_at_call_time(self) -> None:
        with self.settings(REDIS_KEY_SCOPE="one:", REDIS_KEY_NAMESPACE=""):
            self.assertEqual(namespaced_key("x"), "one:x")
        with self.settings(REDIS_KEY_SCOPE="two:", REDIS_KEY_NAMESPACE=""):
            self.assertEqual(namespaced_key("x"), "two:x")
        with self.settings(REDIS_KEY_SCOPE="", REDIS_KEY_NAMESPACE=""):
            self.assertEqual(namespaced_key("x"), "x")

    def test_missing_settings_default_to_empty(self) -> None:
        with mock.patch.object(redis_keys, "settings", SimpleNamespace()):
            self.assertEqual(namespaced_key("draft:7:lock"), "draft:7:lock")
