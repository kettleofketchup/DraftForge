from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from org.models import Organization, OrgApiConnection
from surveys.delivery.queue import queue_response_export
from surveys.models import SurveyExport, SurveyResponse
from surveys.tests.test_models import PersistenceTests


class QueueTests(PersistenceTests):
    def setUp(self) -> None:
        super().setUp()
        self.connection = OrgApiConnection.objects.create(
            organization=self.org,
            name="Survey receiver",
            outbound_base_url="https://receiver.example",
        )
        self.template.export_connection = self.connection
        self.template.export_destination = {
            "origin": "https://receiver.example:443",
            "path": "/api/organizations/42/surveys/",
            "remote_organization_id": "42",
        }
        self.template.save()
        self.survey.export_connection = self.connection
        self.survey.export_destination = self.template.export_destination
        self.survey.save()
        self.response = SurveyResponse.objects.create(
            survey=self.survey,
            revision=self.revision,
            answers={str(self.revision.body["questions"][0]["id"]): "Useful event"},
            event_name="Historical event",
            template_title="Event feedback",
        )

    def test_queue_is_atomic_and_local_only(self) -> None:
        delivery_id = queue_response_export(
            response_id=self.response.pk, connection_id=self.connection.pk
        )
        self.assertEqual(
            queue_response_export(
                response_id=self.response.pk, connection_id=self.connection.pk
            ),
            delivery_id,
        )
        export = SurveyExport.objects.get(delivery_id=delivery_id)
        self.assertEqual(export.state, "held")
        self.assertEqual(export.last_reason, "destination_changed")
        self.assertEqual(export.destination_path, "/api/organizations/42/surveys/")
        self.assertEqual(export.payload["event"]["name"], "Historical event")
        self.assertEqual(
            set(export.payload),
            {
                "schema_version",
                "delivery_id",
                "response_id",
                "organization_id",
                "event",
                "survey",
                "revision",
                "answers",
            },
        )
        self.assertNotIn("user", str(export.payload))
        with self.assertRaises(IntegrityError), transaction.atomic():
            SurveyExport.objects.create(
                response=self.response, connection=self.connection
            )
        with self.assertRaises(RuntimeError), transaction.atomic():
            response = SurveyResponse.objects.create(
                survey=self.survey,
                revision=self.revision,
                answers=self.response.answers,
            )
            queue_response_export(
                response_id=response.pk, connection_id=self.connection.pk
            )
            raise RuntimeError("abort submission")
        self.assertEqual(SurveyResponse.objects.count(), 1)
        self.assertEqual(SurveyExport.objects.count(), 1)
        self.survey.export_connection = None
        self.survey.export_destination = {}
        self.survey.save()
        local = SurveyResponse.objects.create(
            survey=self.survey, revision=self.revision, answers=self.response.answers
        )
        with self.assertRaises(ValidationError):
            queue_response_export(
                response_id=local.pk, connection_id=self.connection.pk
            )
        self.assertFalse(SurveyExport.objects.filter(response=local).exists())

    def test_destination_and_payload_cannot_be_retargeted(self) -> None:
        delivery_id = queue_response_export(
            response_id=self.response.pk, connection_id=self.connection.pk
        )
        export = SurveyExport.objects.get(delivery_id=delivery_id)
        original = export.payload
        self.connection.outbound_base_url = "https://changed.example"
        self.connection.config_version += 1
        self.connection.save()
        self.assertEqual(
            queue_response_export(
                response_id=self.response.pk, connection_id=self.connection.pk
            ),
            delivery_id,
        )
        export.refresh_from_db()
        self.assertEqual(export.destination_origin, "https://receiver.example:443")
        self.assertEqual(export.payload, original)
        export.destination_origin = "https://changed.example:443"
        with self.assertRaises(ValidationError):
            export.save()
        with self.assertRaises(ValidationError):
            SurveyExport.objects.filter(pk=export.pk).update(payload={})

    def test_new_response_retains_original_destination_after_origin_change(
        self,
    ) -> None:
        self.connection.outbound_base_url = "https://changed.example"
        self.connection.config_version += 1
        self.connection.save()

        with transaction.atomic():
            response = SurveyResponse.objects.create(
                survey=self.survey,
                revision=self.revision,
                answers=self.response.answers,
            )
            delivery_id = queue_response_export(
                response_id=response.pk, connection_id=self.connection.pk
            )

        self.assertTrue(SurveyResponse.objects.filter(pk=response.pk).exists())
        export = SurveyExport.objects.get(delivery_id=delivery_id)
        self.assertEqual(export.response_id, response.pk)
        self.assertEqual(export.state, "held")
        self.assertEqual(export.last_reason, "destination_changed")
        self.assertEqual(export.destination_origin, "https://receiver.example:443")
        self.assertEqual(export.destination_path, "/api/organizations/42/surveys/")
        self.assertEqual(export.remote_organization_id, "42")
        self.assertEqual(
            queue_response_export(
                response_id=response.pk, connection_id=self.connection.pk
            ),
            delivery_id,
        )

    def test_cross_org_binding_rejected(self) -> None:
        other = Organization.objects.create(name="Other org")
        self.connection.organization = other
        self.connection.save()
        with self.assertRaises(ValidationError):
            queue_response_export(
                response_id=self.response.pk, connection_id=self.connection.pk
            )
