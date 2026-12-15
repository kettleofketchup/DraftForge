import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase

import events.eligibility as evaluator

BACKEND_DIR = Path(__file__).resolve().parents[2]

PROBE = """
import sys
import django
from django.apps import apps
for name in ("events.eligibility_contract.schemas", "{module}"):
    __import__(name)
loaded = sorted(
    m for m in sys.modules
    if not m.startswith("django.")
    and (".models" in m or m == "events.eligibility")
)
print("ready=%s" % apps.ready)
print("loaded=" + ",".join(loaded))
"""


class EligibilityContractImportTests(SimpleTestCase):
    """The wire contract loads before Django apps, like Celery's worker boot."""

    def _probe(self, module: str, settings_module: str) -> str:
        result = subprocess.run(
            [sys.executable, "-c", PROBE.format(module=module)],
            cwd=BACKEND_DIR,
            env={**os.environ, "DJANGO_SETTINGS_MODULE": settings_module},
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        return result.stdout

    def test_contract_loads_no_models_before_setup(self) -> None:
        for settings_module in ("config.settings_celery", "backend.settings"):
            with self.subTest(settings=settings_module):
                out = self._probe(
                    "events.eligibility_contract.reasons", settings_module
                )
                self.assertIn("ready=False", out)
                loaded = out.split("loaded=", 1)[1].strip()
                self.assertEqual(loaded, "")

    def test_bot_and_task_schemas_load_without_the_evaluator(self) -> None:
        for module in ("discordbot.schemas", "events.schemas"):
            with self.subTest(module=module):
                out = self._probe(module, "config.settings_celery")
                loaded = out.split("loaded=", 1)[1].strip().split(",")
                self.assertNotIn("events.eligibility", loaded)
                self.assertNotIn("events.models", loaded)

    def test_evaluator_package_does_not_reexport_contract_types(self) -> None:
        for name in ("EligibilityResult", "FixAction", "Reason", "Severity", "Rule"):
            with self.subTest(name=name):
                self.assertNotIn(name, evaluator.__all__)
