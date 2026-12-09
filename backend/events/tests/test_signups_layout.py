"""Boundaries of the signup domain inside the events app."""

import ast
import importlib
import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from tests.test_app_boundaries import _imported, _within

SIGNUP_MODULES = frozenset(
    {
        "admission",
        "capacity",
        "friend_id",
        "history",
        "input",
        "ledger",
        "lifecycle",
        "line",
        "line_backfill",
        "merge",
        "overrides",
        "recording",
        "records",
        "registration",
        "reinstate",
        "requirements",
        "reread",
        "serializers",
        "transfer",
        "views",
        "views_records",
        "void",
        "waitlist",
        "window",
    }
)
SIBLING_MODULES = ("tournament_sync", "event_lifecycle", "lobby_password", "repeater")
MODEL_MODULES = ("config", "discord", "event", "signups", "ready_check")


# Load services before ready() wiring can pre-load them; load model targets
# (and line, used by the signup queryset) before the first model import.
IMPORT_BEFORE_READY = """
import importlib
import sys

import django
from django.apps import AppConfig

target = sys.argv[1]
original_import_models = AppConfig.import_models


def import_models(config: AppConfig) -> None:
    AppConfig.import_models = original_import_models
    first = next(iter(config.apps.get_app_configs()))
    first_ready = first.ready

    def ready() -> None:
        assert target not in sys.modules, target
        importlib.import_module(target)
        first_ready()

    if target.startswith("events.models.") or target == "events.signups.line":
        assert target not in sys.modules, target
        importlib.import_module(target)
    else:
        first.ready = ready
    original_import_models(config)


AppConfig.import_models = import_models
django.setup()
assert target in sys.modules, target
"""


def top_level_imports(file: Path) -> set[str]:
    path = file.relative_to(settings.BASE_DIR_PATH).as_posix()
    tree = ast.parse(file.read_text(), filename=path)
    imports = ast.Module(
        body=[
            node for node in tree.body if isinstance(node, ast.Import | ast.ImportFrom)
        ],
        type_ignores=[],
    )
    return {
        full
        for module, name, _line, _type_only in _imported(imports, path)
        for full in (module, f"{module}.{name}" if name else module)
    }


class SignupsLayoutTests(SimpleTestCase):
    base: Path = settings.BASE_DIR_PATH / "events"

    def test_expected_modules(self) -> None:
        self.assertEqual(
            {file.stem for file in (self.base / "signups").glob("*.py")},
            SIGNUP_MODULES | {"__init__"},
        )

    def test_init_is_docstring_only_and_maps_every_module(self) -> None:
        tree = ast.parse((self.base / "signups" / "__init__.py").read_text())
        self.assertEqual(len(tree.body), 1)
        self.assertIsInstance(tree.body[0], ast.Expr)
        docstring = ast.get_docstring(tree)
        self.assertIsNotNone(docstring)
        mapped = {
            line.split(":", 1)[0].removeprefix("- ")
            for line in (docstring or "").splitlines()
            if line.startswith("- ")
        }
        self.assertEqual(mapped, SIGNUP_MODULES)

    def test_events_views_dropped_moved_imports(self) -> None:
        views = importlib.import_module("events.views")
        self.assertFalse(hasattr(views, "ensure_self_serve"))
        self.assertFalse(hasattr(views, "evaluate_signup"))

    def test_roster_imports_no_signups(self) -> None:
        imports = top_level_imports(self.base / "roster.py")
        self.assertFalse(any(_within(module, "events.signups") for module in imports))

    def test_direction_rules(self) -> None:
        forbidden = {
            f"events.{name}" for name in (*SIBLING_MODULES, "views", "serializers")
        }
        for file in sorted((self.base / "signups").glob("*.py")):
            with self.subTest(module=file.stem):
                blocked = (
                    {"events.views"}
                    if file.stem in {"views", "serializers"}
                    else forbidden
                )
                imports = top_level_imports(file)
                self.assertEqual(
                    {
                        name
                        for name in imports
                        if any(_within(name, target) for target in blocked)
                    },
                    set(),
                )
        self.assertFalse(
            any(
                _within(name, "events.discord")
                for name in top_level_imports(self.base / "signups" / "input.py")
            )
        )

    def test_each_module_imports_in_fresh_subprocess(self) -> None:
        modules = (
            *(f"events.signups.{name}" for name in sorted(SIGNUP_MODULES)),
            *(f"events.models.{name}" for name in MODEL_MODULES),
            *(f"events.{name}" for name in SIBLING_MODULES),
        )
        env = {
            **os.environ,
            "DJANGO_SETTINGS_MODULE": os.environ.get(
                "DJANGO_SETTINGS_MODULE", "backend.settings"
            ),
        }
        for module in modules:
            with self.subTest(module=module):
                result = subprocess.run(
                    [sys.executable, "-c", IMPORT_BEFORE_READY, module],
                    cwd=settings.BASE_DIR_PATH,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_names_report_their_home(self) -> None:
        homes = {
            "events.signups.lifecycle": ("process_rsvp",),
            "events.signups.waitlist": ("_promote_from_waitlist",),
            "events.signups.void": ("void_withdrawal",),
            "events.signups.reinstate": ("reinstate_signup",),
            "events.signups.transfer": ("transfer_spot", "SpotTransferResult"),
            "events.signups.input": ("apply_signup_input",),
            "events.tournament_sync": ("create_tournament_for_event",),
            "events.event_lifecycle": ("teardown_event",),
            "events.lobby_password": ("regenerate_event_lobby_password",),
            "events.repeater": ("sync_future_events",),
            "events.signups.views": ("EventSignupViewSet",),
            "events.signups.serializers": (
                "EventSignupSerializer",
                "SignupLedgerEntrySerializer",
                "SpotTransferRequestSerializer",
            ),
            "events.models.signups": ("EventSignup", "SignupLedgerEntry"),
        }
        for module, names in homes.items():
            for name in names:
                with self.subTest(module=module, name=name):
                    self.assertEqual(
                        getattr(importlib.import_module(module), name).__module__,
                        module,
                    )
