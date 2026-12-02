import json
import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase


class ApiSchemaTests(SimpleTestCase):
    def test_isolated_export_includes_all_public_contracts(self) -> None:
        exporter = Path(__file__).resolve().parents[1] / "export_schema.py"
        env = {
            key: value
            for key, value in os.environ.items()
            if key != "DJANGO_SETTINGS_MODULE"
        }
        result = subprocess.run(
            [sys.executable, "-I", str(exporter)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        schema = json.loads(result.stdout)["schema"]
        definitions = schema["$defs"]
        for name in (
            "DraftRequest",
            "SubmitRequest",
            "DraftResult",
            "SubmissionResult",
            "InvitationResult",
            "TemplatePublishBody",
            "TemplateArchiveBody",
            "TemplateResult",
            "EventSelectionBody",
            "EventSurveysResult",
            "EventRevisionBody",
            "FutureInvitationsBody",
            "SurveyResultsPage",
            "SurveySummary",
            "SurveyDeliveriesPage",
            "ResumeSurveyExportBody",
        ):
            self.assertIn(name, definitions)
        self.assertEqual(
            set(definitions["ResponseRecord"]["properties"]),
            {
                "response_id",
                "revision_id",
                "questionnaire",
                "answers",
                "event_name",
                "template_title",
            },
        )
        self.assertEqual(
            set(definitions["DeliveryRecord"]["properties"]),
            {"delivery_id", "state", "reason", "connection_id", "config_version"},
        )

    def test_api_module_does_not_load_django(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; import surveys.api_schemas; assert 'django' not in sys.modules",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
