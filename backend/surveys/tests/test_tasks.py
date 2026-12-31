import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.test import SimpleTestCase

from surveys import internal_client
from surveys.internal_schemas import SurveyDMPlan
from surveys.tasks import dispatch_due_surveys


class SurveyTaskTests(SimpleTestCase):
    def test_export_http_timeout_covers_twenty_bounded_requests(self) -> None:
        response = SimpleNamespace(status_code=200, json=lambda: {"dispatched": 2})
        with patch.object(
            internal_client.transport, "post", return_value=response
        ) as post:
            self.assertEqual(internal_client.dispatch_exports(), 2)
        self.assertGreaterEqual(post.call_args.kwargs.get("timeout", 30), 300)
        self.assertEqual(
            post.call_args.args, ("/surveys/export-dispatch/", {"limit": 20})
        )

    def plan(self) -> SurveyDMPlan:
        invitation_id = uuid4()
        return SurveyDMPlan(
            survey_id=uuid4(),
            idempotency_key=f"post_event_survey:invitation:{invitation_id}:invitation",
            recipient_user_id=7,
            organization_id=8,
            discord_user_id="12345",
            content="Survey invitation",
            survey_claim={
                "invitation_id": invitation_id,
                "purpose": "invitation",
                "fence": uuid4(),
            },
        )

    def test_worker_does_not_trust_duplicate_outcome(self) -> None:
        plan = self.plan()
        with (
            patch("surveys.tasks.internal_client.reconcile", return_value=True),
            patch("surveys.tasks.internal_client.plan_dms", return_value=(plan,)),
            patch("surveys.tasks.internal_client.authorize_dm", return_value=True),
            patch("surveys.tasks.internal_client.finalize_dm", return_value="pending"),
            patch("surveys.tasks.send_dm", return_value=object()) as sender,
        ):
            result = dispatch_due_surveys()
        self.assertEqual(result, {"planned": 1, "pending": 1})
        request = sender.call_args.args[0]
        self.assertEqual(request.survey_claim, plan.survey_claim)
        self.assertEqual(
            request.context, {"survey_id": str(plan.survey_id), "purpose": "invitation"}
        )

    def test_failed_authorization_and_unavailable_ledger_fail_closed(self) -> None:
        plan = self.plan()
        with (
            patch("surveys.tasks.internal_client.reconcile", return_value=True),
            patch("surveys.tasks.internal_client.plan_dms", return_value=(plan,)),
            patch("surveys.tasks.internal_client.authorize_dm", return_value=False),
            patch("surveys.tasks.internal_client.finalize_dm", return_value="stale"),
            patch("surveys.tasks.send_dm") as sender,
        ):
            self.assertEqual(dispatch_due_surveys(), {"planned": 1, "stale": 1})
        sender.assert_not_called()

    def test_worker_boots_and_runs_with_no_database(self) -> None:
        code = """
import importlib.util
import sys
from unittest.mock import patch
from uuid import uuid4
from config.celery_light import app
from config.celery import app as normal_app
from django.conf import settings
app.loader.import_default_modules()
assert "surveys.tasks.dispatch_due_surveys" in app.tasks
assert app.conf.beat_schedule["dispatch-due-surveys"]["schedule"] == 60.0
assert normal_app.conf.beat_schedule["dispatch-due-surveys"]["schedule"] == 60.0
from discordbot.dm.types import ClaimResult
from discordbot.models import DMStatus
from surveys.internal_schemas import SurveyDMPlan
from surveys.tasks import dispatch_due_surveys
plan = SurveyDMPlan(survey_id=uuid4(), idempotency_key="survey-test", recipient_user_id=7,
    organization_id=8, discord_user_id=None, content="Survey invitation",
    survey_claim={"invitation_id": uuid4(), "purpose": "invitation", "fence": uuid4()})
with patch("surveys.internal_client.reconcile", return_value=True), patch("surveys.internal_client.plan_dms", return_value=(plan,)), patch("surveys.internal_client.authorize_dm", return_value=True), patch("surveys.internal_client.finalize_dm", return_value="skipped"), patch("discordbot.dm.send.claim_dm", return_value=ClaimResult(id=1, granted=True, status=DMStatus.SKIPPED_NO_DISCORD, attempts=1, created=True)):
    assert dispatch_due_surveys() == {"planned": 1, "skipped": 1}
assert all(db["ENGINE"] == "django.db.backends.dummy" for db in settings.DATABASES.values())
from surveys.tasks import dispatch_due_exports
with patch("surveys.internal_client.dispatch_exports", return_value=3):
    assert dispatch_due_exports() == {"dispatched": 3}
assert app.conf.beat_schedule["dispatch-due-survey-exports"]["schedule"] == 60.0
assert normal_app.conf.beat_schedule["dispatch-due-survey-exports"]["schedule"] == 60.0
assert "surveys.delivery.export" not in sys.modules
assert "surveys.delivery.dm" not in sys.modules
assert "surveys.services.scheduler" not in sys.modules
assert "discordbot.dm.ledger" not in sys.modules
assert importlib.util.find_spec("discordbot.dm.ledger") is not None
"""
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=Path(__file__).resolve().parents[2],
            env={**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings_celery"},
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
