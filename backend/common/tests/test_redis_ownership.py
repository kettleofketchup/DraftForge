import ast
from collections.abc import Callable
from importlib.util import resolve_name
from pathlib import Path
from types import ModuleType
from unittest import mock

from django.test import SimpleTestCase

import common
from common import redis_client, redis_keys
from discordbot import rate_limit
from discordbot.activity import fake as activity_fake
from discordbot.activity import intent as activity_intent
from discordbot.live import worker as live_worker
from draft.services import hero_chat
from draft.tasks import draft_tick, team_tick
from events import signup_post_lock, voice_presence

FACTORY_CONSUMERS: tuple[ModuleType, ...] = (
    draft_tick,
    team_tick,
    hero_chat,
    voice_presence,
    signup_post_lock,
    live_worker,
)
KEY_CONSUMERS: tuple[ModuleType, ...] = (
    draft_tick,
    team_tick,
    hero_chat,
    voice_presence,
    signup_post_lock,
    live_worker,
    activity_fake,
    activity_intent,
    rate_limit,
)
HELPER_MODULES: tuple[ModuleType, ...] = (redis_client, redis_keys)
ALLOWED_ROOTS: frozenset[str] = frozenset({"redis", "django"})


def _resolve(module_name: str, level: int, name: str) -> str:
    if not level:
        return name
    relative = "." * level + name
    try:
        return resolve_name(relative, module_name.rpartition(".")[0])
    except ImportError:
        return relative


def collect_forbidden_imports(source: str, module_name: str) -> list[str]:
    """Return every imported module outside ALLOWED_ROOTS, nested imports included."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        targets: list[str] = []
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = (
                [node.module] if node.module else [alias.name for alias in node.names]
            )
            targets = [_resolve(module_name, node.level, name) for name in names]
        found.extend(t for t in targets if t.split(".")[0] not in ALLOWED_ROOTS)
    return found


class RedisOwnershipTests(SimpleTestCase):
    def test_consumer_bindings_share_canonical_factory(self) -> None:
        for module in FACTORY_CONSUMERS:
            with self.subTest(consumer=module.__name__):
                self.assertIs(module.get_redis_client, redis_client.get_redis_client)
        for module in KEY_CONSUMERS:
            with self.subTest(consumer=module.__name__):
                self.assertIs(module.namespaced_key, redis_keys.namespaced_key)

    def test_injected_client_visible_across_consumers(self) -> None:
        stand_in = object()
        with mock.patch.dict(redis_client._clients, clear=True):
            redis_client.set_client_for_tests(stand_in)
            for module in FACTORY_CONSUMERS:
                factory: Callable[[], object] = module.get_redis_client
                with self.subTest(consumer=module.__name__):
                    self.assertIs(factory(), stand_in)

    def test_helpers_have_no_project_domain_imports(self) -> None:
        for module in HELPER_MODULES:
            assert module.__file__ is not None
            source = Path(module.__file__).read_text()
            with self.subTest(helper=module.__name__):
                self.assertEqual(collect_forbidden_imports(source, module.__name__), [])

    def test_collector_detects_project_imports(self) -> None:
        cases: list[tuple[str, list[str]]] = [
            ("import app.models\n", ["app.models"]),
            ("from app import cache_utils\n", ["app"]),
            ("from app.models import CustomUser\n", ["app.models"]),
            (
                "def f() -> None:\n    from app.models import CustomUser\n",
                ["app.models"],
            ),
            ("from .game import GameType\n", ["common.game"]),
            ("from . import game\n", ["common.game"]),
            ("from .app import models\n", ["common.app"]),
            ("from .. import app\n", ["..app"]),
            ("import redis\nfrom django.conf import settings\n", []),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(
                    collect_forbidden_imports(source, "common.redis_client"),
                    expected,
                )

    def test_common_initializer_remains_empty(self) -> None:
        assert common.__file__ is not None
        tree = ast.parse(Path(common.__file__).read_text())
        self.assertEqual(tree.body, [])
