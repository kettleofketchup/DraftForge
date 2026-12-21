import ast
import os
import subprocess
import sys
from importlib.util import resolve_name
from pathlib import Path
from types import ModuleType

from django.test import SimpleTestCase

import app.internal_client
import common.internal_client
import org.internal_client
from app.internal_client import (
    discord,
    events,
)
from backend import test_runner
from common.internal_client import transport
from discordbot import activity_launch_gateway, live_worker
from discordbot.internal_client import (
    bot_actions,
    dm_ledger,
    leadership_actions,
    live_messages,
    membership_sync,
    server_management,
    signup_actions,
    team_channels,
    voice_actions,
)
from events import signup_post_send
from events import tasks as event_tasks
from events.tasks import logging as event_task_logging
from lobby import internal_api as lobby_internal_api
from notifications import internal_client as notifications_internal_client
from opsnotices import internal_client as opsnotices_internal_client
from org.internal_client import mmr_requests, org_api_sync
from steam import internal_client as steam_internal_client
from tournament import internal_client as tournament_internal_client
from user import internal_client as user_internal_client

TRANSPORT_ROOTS: frozenset[str] = frozenset(
    {"os", "requests", "structlog", "telemetry"}
)
BACKEND_DIR: Path = Path(__file__).resolve().parents[2]

TRANSPORT_CONSUMERS: tuple[ModuleType, ...] = (
    discord,
    events,
    mmr_requests,
    opsnotices_internal_client,
    org_api_sync,
    steam_internal_client,
    bot_actions,
    dm_ledger,
    leadership_actions,
    live_messages,
    server_management,
    signup_actions,
    team_channels,
    voice_actions,
    activity_launch_gateway,
    lobby_internal_api,
    notifications_internal_client,
    tournament_internal_client,
    user_internal_client,
    event_tasks,
    test_runner,
)
UNAVAILABLE_CONSUMERS: tuple[ModuleType, ...] = (
    live_worker,
    live_messages,
    signup_post_send,
    event_task_logging,
    event_tasks,
)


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
    """Return every imported module outside allowed_roots, nested imports included."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        targets: list[str] = []
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = (
                [node.module] if node.module else [alias.name for alias in node.names]
            )
            targets = [_resolve_import(module_name, node.level, name) for name in names]
        found.extend(t for t in targets if t.split(".")[0] not in allowed_roots)
    return found


class InternalClientOwnershipTests(SimpleTestCase):
    def test_collector_rejects_nested_and_relative_imports(self) -> None:
        self.assertCountEqual(
            collect_forbidden_imports(
                "def f():\n    from django.db import models\nfrom . import x\n",
                "common.internal_client.transport",
                TRANSPORT_ROOTS,
            ),
            ["django.db", "common.internal_client.x"],
        )

    def test_transport_imports_only_its_approved_roots(self) -> None:
        source = Path(transport.__file__).read_text()
        self.assertEqual(
            collect_forbidden_imports(
                source, "common.internal_client.transport", TRANSPORT_ROOTS
            ),
            [],
        )

    def test_package_initializer_is_empty(self) -> None:
        self.assertEqual(Path(common.internal_client.__file__).read_text(), "")

    def test_org_package_initializer_is_empty(self) -> None:
        self.assertEqual(Path(org.internal_client.__file__).read_text(), "")

    def test_mmr_client_loads_without_org_api_sync(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys, org.internal_client.mmr_requests; "
                "print('org.internal_client.org_api_sync' in sys.modules, "
                "'org.api_connections' in sys.modules)",
            ],
            cwd=BACKEND_DIR,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(result.stdout.split(), ["False", "False"])

    def test_consumers_bind_the_canonical_module(self) -> None:
        for module in TRANSPORT_CONSUMERS:
            with self.subTest(consumer=module.__name__):
                self.assertIs(module.transport, transport)
        self.assertIs(membership_sync.default_transport, transport)

    def test_consumers_share_the_unavailable_class(self) -> None:
        for module in UNAVAILABLE_CONSUMERS:
            with self.subTest(consumer=module.__name__):
                self.assertIs(
                    module.InternalAPIUnavailable, transport.InternalAPIUnavailable
                )

    def test_preserved_values(self) -> None:
        self.assertEqual(transport.TIMEOUT, 30)
        self.assertEqual(
            transport.LOG_BASE,
            {
                "system": "internal_client",
                "subsystem": "http",
                "tags": ["internal_api", "outbound"],
                "tags_csv": "internal_api,outbound",
            },
        )

    def test_logger_name_is_unchanged(self) -> None:
        tree = ast.parse(Path(transport.__file__).read_text())
        calls: list[ast.Call] = [
            node.value
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "log" for t in node.targets)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "get_logger"
        ]
        self.assertEqual(len(calls), 1)
        first = calls[0].args[0]
        assert isinstance(first, ast.Constant)
        self.assertEqual(first.value, "app.internal_client")

    def test_env_default_urls(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from common.internal_client import transport as t; "
                "print(t.INTERNAL_API_URL); print(t.API_BASE_URL)",
            ],
            env={
                k: v
                for k, v in os.environ.items()
                if k not in {"INTERNAL_API_URL", "API_BASE_URL"}
            },
            cwd=BACKEND_DIR,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(
            result.stdout.splitlines(),
            ["http://backend:8000/api/internal", "http://backend:8000/api"],
        )

    def test_app_package_drops_transport_reexports(self) -> None:
        pkg = app.internal_client
        self.assertFalse(hasattr(pkg, "transport"))
        self.assertFalse(hasattr(pkg, "InternalAPIUnavailable"))
        self.assertNotIn("transport", pkg.__all__)
        self.assertNotIn("InternalAPIUnavailable", pkg.__all__)
