import json
from unittest.mock import patch

from django.utils import timezone

from common.safe_http.types import SafeHttpRawResponse
from org.models import OrgApiConnection
from surveys.delivery import export
from surveys.delivery.queue import queue_response_export
from surveys.models import SurveyExport, SurveyResponse
from surveys.tests.test_submissions import RespondentFixture


class InitialExportSchedulingTests(RespondentFixture):
    def enable_export(self) -> OrgApiConnection:
        connection = self.bind_export()
        connection.enabled = True
        connection.survey_push_enabled = True
        connection.outbound_authorizer = self.admin
        connection.survey_push_config = {
            "path": "/api/organizations/{org_id}/surveys/",
            "remote_organization_id": "42",
        }
        connection.save()
        return connection

    @patch.object(export, "survey_export_available", return_value=True)
    def test_submission_is_delivered_by_periodic_dispatch_without_resume(
        self, gate: object
    ) -> None:
        self.enable_export()
        with patch.object(export, "request_bytes") as transport:
            self.assertEqual(self.submit().status, "submitted")
            transport.assert_not_called()
            row = SurveyExport.objects.get()
            self.assertEqual(row.state, "pending")
            self.assertIsNotNone(row.due_at)
            self.assertEqual(row.attempts, 0)
            transport.return_value = SafeHttpRawResponse(
                status=200,
                body=json.dumps(
                    {
                        "delivery_id": str(row.delivery_id),
                        "status": "applied",
                        "applied": True,
                        "durable": True,
                    }
                ).encode(),
            )
            self.assertEqual(export.dispatch_exports(now=timezone.now(), limit=20), 1)
            self.assertEqual(export.dispatch_exports(now=timezone.now(), limit=20), 0)
        transport.assert_called_once()
        self.assertEqual(
            transport.call_args.args[0].idempotency_key, str(row.delivery_id)
        )
        row.refresh_from_db()
        self.assertEqual(row.state, "applied")
        self.assertEqual(row.attempts, 1)
        self.assertEqual(SurveyResponse.objects.get().answers, self.answers)

    def assert_held_submission(self, condition: str, reason: str) -> None:
        connection = self.enable_export()
        if condition == "destination_drift":
            connection.outbound_base_url = "https://changed.example"
        elif condition == "unauthorized":
            connection.outbound_authorizer = None
        elif condition == "disabled":
            connection.survey_push_enabled = False
        connection.save()
        with (
            patch.object(
                export,
                "survey_export_available",
                return_value=condition != "unavailable",
            ),
            patch.object(export, "request_bytes") as transport,
        ):
            self.assertEqual(self.submit().status, "submitted")
            row = SurveyExport.objects.get()
            self.assertEqual(row.state, "held")
            self.assertEqual(row.last_reason, reason)
            self.assertIsNone(row.due_at)
            self.assertEqual(export.dispatch_exports(now=timezone.now(), limit=20), 0)
        self.assertEqual(SurveyResponse.objects.get().answers, self.answers)
        self.assertEqual(row.destination_origin, "https://receiver.example:443")
        self.assertEqual(row.destination_path, "/api/organizations/42/surveys/")
        connection.outbound_base_url = "https://receiver.example"
        connection.outbound_authorizer = self.admin
        connection.survey_push_enabled = True
        connection.save()
        with (
            patch.object(export, "survey_export_available", return_value=True),
            patch.object(export, "request_bytes") as recovered_transport,
        ):
            self.assertEqual(
                queue_response_export(
                    response_id=row.response_id, connection_id=connection.pk
                ),
                row.delivery_id,
            )
            self.assertEqual(export.dispatch_exports(now=timezone.now(), limit=20), 0)
        transport.assert_not_called()
        recovered_transport.assert_not_called()
        row.refresh_from_db()
        self.assertEqual(row.state, "held")
        self.assertEqual(row.attempts, 0)

    def test_unavailable_capability_retains_submission_and_held_intent(self) -> None:
        self.assert_held_submission("unavailable", "survey_writeback_unavailable")

    def test_destination_drift_retains_submission_and_original_held_intent(
        self,
    ) -> None:
        self.assert_held_submission("destination_drift", "destination_changed")

    def test_unauthorized_connection_retains_submission_and_held_intent(self) -> None:
        self.assert_held_submission("unauthorized", "authority_lost")

    def test_disabled_direction_retains_submission_and_held_intent(self) -> None:
        self.assert_held_submission("disabled", "direction_disabled")
