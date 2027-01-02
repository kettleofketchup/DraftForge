import json
import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase

from seasons import export_schema

EXPORTER = Path(__file__).resolve().parents[1] / "export_schema.py"


class SeasonApiSchemaTest(SimpleTestCase):
    def test_bundle_contains_season_models(self) -> None:
        definitions = export_schema.bundle()["schema"]["$defs"]
        for name in (
            "SeasonCreate",
            "SeasonUpdate",
            "TransitionRequest",
            "DivisionCreate",
            "DivisionUpdate",
            "DivisionOut",
            "SeasonDetail",
            "SeasonListItem",
            "SeasonListOut",
            "LeagueSeasonsViewer",
            "ViewerBlock",
            "SeasonSettingsBody",
            "MemberRef",
            "TeamRegistration",
            "MemberAdd",
            "TeamDecision",
            "SeasonTeamOut",
            "EligibleUsersOut",
            "SeasonTemplateWrite",
            "SeasonTemplateOut",
            "SeasonTemplateListOut",
            "SaveAsTemplate",
            "NotificationConfig",
            "NotificationOptionsOut",
            "SeasonNotificationsOut",
            "MyNotificationsBody",
            "MyNotificationsOut",
        ):
            self.assertIn(name, definitions)
        self.assertEqual(definitions["SeasonDetail"]["additionalProperties"], False)
        self.assertEqual(
            definitions["SeasonCreate"]["properties"]["name"]["maxLength"], 100
        )
        self.assertEqual(
            definitions["TeamRegistration"]["properties"]["name"]["maxLength"], 64
        )
        for name in ("SeasonTemplateWrite", "SaveAsTemplate"):
            properties = definitions[name]["properties"]
            self.assertEqual(properties["name"]["maxLength"], 64)
            self.assertEqual(properties["description"]["maxLength"], 500)

    def test_export_runs_without_django(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "DJANGO_SETTINGS_MODULE"}
        result = subprocess.run(
            [sys.executable, "-I", str(EXPORTER)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SeasonDetail", json.loads(result.stdout)["schema"]["$defs"])

    def test_api_module_does_not_load_django(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; import seasons.api_schemas; "
                "assert 'django' not in sys.modules",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
