import ast
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase
from django.utils import timezone

from events.models import Event
from surveys import hooks

CALLER_APPS = ("app", "events", "org", "user")
PUBLIC_MODULE = "surveys.hooks"


def _production_files(app: str) -> list[Path]:
    root = Path(settings.BASE_DIR) / app
    return [
        path
        for path in root.rglob("*.py")
        if "tests" not in path.relative_to(root).parts
        and "migrations" not in path.relative_to(root).parts
        and not path.name.startswith("test")
    ]


def _survey_imports(path: Path) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[0] == "surveys"]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module == "surveys":
                found += [f"surveys.{a.name}" for a in node.names]
            elif node.module.startswith("surveys."):
                found.append(node.module)
    return found


class SurveyHookBoundaryTest(SimpleTestCase):
    def test_callers_import_only_the_public_facade(self) -> None:
        violations = [
            f"{path.relative_to(settings.BASE_DIR)}: {module}"
            for app in CALLER_APPS
            for path in _production_files(app)
            for module in _survey_imports(path)
            if module != PUBLIC_MODULE
        ]
        self.assertEqual(violations, [])

    def test_scanner_flags_private_survey_imports(self) -> None:
        source = (
            "import surveys.models\n"
            "from surveys import hooks, models\n"
            "from surveys.services.lifecycle import pause_event\n"
            "from surveys.hooks import completed\n"
        )
        with patch.object(Path, "read_text", return_value=source):
            found = _survey_imports(Path("events/example.py"))
        self.assertEqual(
            [m for m in found if m != PUBLIC_MODULE],
            ["surveys.models", "surveys.models", "surveys.services.lifecycle"],
        )

    def test_known_callers_use_the_facade(self) -> None:
        callers = {
            "app/admin.py",
            "events/completion.py",
            "events/event_lifecycle.py",
            "events/reopen.py",
            "org/api_connections/runs.py",
            "org/conduct/finalize.py",
            "org/profile_merge.py",
            "user/discord_accounts.py",
            "user/views_account.py",
        }
        for caller in callers:
            with self.subTest(caller=caller):
                path = Path(settings.BASE_DIR) / caller
                self.assertEqual(_survey_imports(path), [PUBLIC_MODULE])


class SurveyHookDelegationTest(SimpleTestCase):
    now: datetime

    def setUp(self) -> None:
        self.now = timezone.now()

    def test_completed_passes_the_loaded_event(self) -> None:
        event = Event(pk=5)
        with patch.object(hooks, "reconcile_completed_event") as target:
            hooks.completed(event, self.now)
        target.assert_called_once_with(event=event, now=self.now)

    def test_event_id_hooks(self) -> None:
        with patch.object(hooks, "pause_event") as target:
            hooks.reopened(5, self.now)
        target.assert_called_once_with(event_id=5, now=self.now)
        with patch.object(hooks, "close_event_surveys") as target:
            hooks.closed(5, "deleted", self.now)
        target.assert_called_once_with(event_id=5, reason="deleted", now=self.now)
        with patch.object(hooks, "reconcile_enrolled_event") as target:
            hooks.attendance_finalized(5, self.now)
        target.assert_called_once_with(event_id=5, now=self.now)

    def test_identity_hooks(self) -> None:
        with patch.object(hooks, "merge_invitation_identity") as target:
            hooks.identity_merged(3, 4)
        target.assert_called_once_with(drop_user_id=3, keep_user_id=4)
        with patch.object(hooks, "forget_invitation_identity") as target:
            hooks.identity_forgotten(3)
        target.assert_called_once_with(user_id=3)
