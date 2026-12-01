import ast
import asyncio
import json
import os
import subprocess
import sys
import threading
from importlib.util import resolve_name
from pathlib import Path
from typing import Any
from unittest.mock import patch

from django.test import SimpleTestCase

import common
import common.channel_layers as channel_layers_module
import common.consumer_db as consumer_db_module
from draft.consumers import hero, team
from tournament import consumers as tournament_consumers

LAYER_ROOTS: frozenset[str] = frozenset(
    {"asyncio", "weakref", "typing", "channels_redis"}
)
EXECUTOR_ROOTS: frozenset[str] = frozenset({"collections", "concurrent", "channels"})


def _resolve_import(module_name: str, level: int, name: str) -> str:
    if not level:
        return name
    relative = "." * level + name
    try:
        return resolve_name(relative, module_name.rpartition(".")[0])
    except ImportError:
        return relative


def collect_forbidden_imports(
    source: str, module_name: str, allowed_roots: frozenset[str]
) -> list[str]:
    forbidden: list[str] = []
    for node in ast.walk(ast.parse(source)):
        targets: list[str] = []
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = (
                [node.module] if node.module else [alias.name for alias in node.names]
            )
            targets = [_resolve_import(module_name, node.level, name) for name in names]
        forbidden.extend(
            target for target in targets if target.split(".")[0] not in allowed_roots
        )
    return forbidden


def _channel_settings(disable_cache: bool) -> dict[str, Any]:
    env = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "backend.settings",
        "TEST": "true",
        "DISABLE_CACHE": "true" if disable_cache else "false",
    }
    code = (
        "import json\n"
        "from django.conf import settings\n"
        "from django.utils.module_loading import import_string\n"
        "from common.channel_layers import LoopSafeRedisChannelLayer\n"
        "config = settings.CHANNEL_LAYERS['default']\n"
        "backend = config['BACKEND']\n"
        "layer_class = import_string(backend)\n"
        "kwargs = config.get('CONFIG', {})\n"
        "layer = layer_class(**kwargs)\n"
        "print(json.dumps({\n"
        "    'backend': backend,\n"
        "    'canonical': layer_class is LoopSafeRedisChannelLayer,\n"
        "    'clean_lock': type(getattr(layer, 'receive_clean_locks', None)).__name__,\n"
        "    'hosts': kwargs.get('hosts'),\n"
        "    'prefix': getattr(layer, 'prefix', None),\n"
        "    'namespace': settings.REDIS_KEY_NAMESPACE,\n"
        "    'redis_host': settings.REDIS_HOST,\n"
        "    'has_config': 'CONFIG' in config,\n"
        "}))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[2],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-3000:]
    return json.loads(result.stdout.strip().splitlines()[-1])


class WebSocketOwnershipTests(SimpleTestCase):
    def test_dependency_collector_rejects_nested_and_relative_domain_imports(
        self,
    ) -> None:
        cases: tuple[tuple[str, list[str]], ...] = (
            ("import app.models", ["app.models"]),
            ("from draft import models", ["draft"]),
            (
                "def nested():\n    from tournament.models import Tournament",
                ["tournament.models"],
            ),
            ("from . import game", ["common.game"]),
            ("from .game import GameType", ["common.game"]),
            ("from .. import app", ["..app"]),
        )
        for module_name, roots in (
            ("common.channel_layers", LAYER_ROOTS),
            ("common.consumer_db", EXECUTOR_ROOTS),
        ):
            for source, expected in cases:
                with self.subTest(module=module_name, source=source):
                    self.assertEqual(
                        collect_forbidden_imports(source, module_name, roots), expected
                    )
        for source in (
            "import asyncio",
            "import weakref",
            "from typing import Any",
            "from channels_redis.core import ChannelLock, RedisChannelLayer",
        ):
            with self.subTest(approved_layer=source):
                self.assertEqual(
                    collect_forbidden_imports(
                        source, "common.channel_layers", LAYER_ROOTS
                    ),
                    [],
                )
        for source in (
            "from collections.abc import Awaitable, Callable",
            "from concurrent.futures import ThreadPoolExecutor",
            "from channels.db import database_sync_to_async",
        ):
            with self.subTest(approved_executor=source):
                self.assertEqual(
                    collect_forbidden_imports(
                        source, "common.consumer_db", EXECUTOR_ROOTS
                    ),
                    [],
                )
        self.assertEqual(
            collect_forbidden_imports(
                "import channels", "common.channel_layers", LAYER_ROOTS
            ),
            ["channels"],
        )
        self.assertEqual(
            collect_forbidden_imports(
                "import channels_redis", "common.consumer_db", EXECUTOR_ROOTS
            ),
            ["channels_redis"],
        )

    def test_helpers_use_only_their_approved_dependencies(self) -> None:
        for module, roots in (
            (channel_layers_module, LAYER_ROOTS),
            (consumer_db_module, EXECUTOR_ROOTS),
        ):
            with self.subTest(module=module.__name__):
                self.assertEqual(
                    collect_forbidden_imports(
                        Path(module.__file__).read_text(), module.__name__, roots
                    ),
                    [],
                )

    def test_common_initializer_remains_empty(self) -> None:
        self.assertEqual(ast.parse(Path(common.__file__).read_text()).body, [])

    def test_redis_backend_settings_resolve_canonical_layer(self) -> None:
        facts = _channel_settings(disable_cache=False)
        self.assertEqual(
            facts["backend"], "common.channel_layers.LoopSafeRedisChannelLayer"
        )
        self.assertIs(facts["canonical"], True)
        self.assertEqual(facts["clean_lock"], "PerLoopChannelLock")
        self.assertEqual(facts["hosts"], [[facts["redis_host"], 6379]])
        self.assertTrue(facts["namespace"])
        self.assertEqual(facts["prefix"], "asgi:" + facts["namespace"])
        self.assertIs(facts["has_config"], True)

    def test_cache_disabled_settings_keep_in_memory_layer(self) -> None:
        facts = _channel_settings(disable_cache=True)
        self.assertEqual(facts["backend"], "channels.layers.InMemoryChannelLayer")
        self.assertIs(facts["has_config"], False)

    def test_consumer_bindings_share_canonical_decorator(self) -> None:
        for module in (hero, team, tournament_consumers):
            with self.subTest(consumer=module.__name__):
                self.assertIs(module.consumer_db, consumer_db_module.consumer_db)

    def test_independent_wrappers_share_live_executor(self) -> None:
        @consumer_db_module.consumer_db
        def first() -> tuple[str, str]:
            return "first result", threading.current_thread().name

        @consumer_db_module.consumer_db
        def second() -> tuple[str, str]:
            return "second result", threading.current_thread().name

        executor = consumer_db_module._consumer_db_executor
        self.assertIs(first._executor, executor)
        self.assertIs(second._executor, executor)
        self.assertIs(first._thread_sensitive, False)
        self.assertIs(second._thread_sensitive, False)
        self.assertEqual(executor._max_workers, 16)
        self.assertEqual(executor._thread_name_prefix, "ws-db")

        async def scenario() -> tuple[tuple[str, str], tuple[str, str]]:
            first_result = await first()
            second_result = await second()
            return first_result, second_result

        with patch("channels.db.close_old_connections"):
            first_result, second_result = asyncio.run(scenario())

        self.assertEqual(first_result[0], "first result")
        self.assertEqual(second_result[0], "second result")
        self.assertTrue(first_result[1].startswith("ws-db"), first_result[1])
        self.assertTrue(second_result[1].startswith("ws-db"), second_result[1])
        self.assertIs(executor._shutdown, False)
