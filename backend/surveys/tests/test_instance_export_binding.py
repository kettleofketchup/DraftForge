from typing import Any

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from events.constants import EventState
from events.models import Event
from org.models import Organization, OrgApiConnection
from surveys.models import EventSurvey, SurveyExport, SurveyInvitation, SurveyResponse
from surveys.services.lifecycle import reconcile_event
from surveys.tests.test_templates import body_data


class InstanceExportBindingTests(TestCase):
    def setUp(self) -> None:
        self.now = timezone.now()
        self.admin = CustomUser.objects.create_user(username="binding-admin")
        self.actor = CustomUser.objects.create_user(username="binding-respondent")
        self.org = Organization.objects.create(name="Binding org", owner=self.admin)
        self.connection_a = OrgApiConnection.objects.create(
            organization=self.org,
            name="Receiver A",
            outbound_base_url="https://receiver-a.example",
        )
        self.connection_b = OrgApiConnection.objects.create(
            organization=self.org,
            name="Receiver B",
            outbound_base_url="https://receiver-b.example",
        )
        self.client = APIClient()
        self.url = f"/api/surveys/organizations/{self.org.pk}/templates/"
        self.configuration: dict[str, Any] = {
            "questionnaire": body_data(),
            "audience": "staff",
            "timing": {},
            "enabled": True,
            "default_selected": True,
            "export_connection_id": self.connection_a.pk,
        }
        self.client.force_authenticate(self.admin)
        response = self.client.post(self.url, self.configuration, format="json")
        self.assertEqual(response.status_code, 201)
        self.template = response.json()

    def materialize(self) -> EventSurvey:
        event = Event.objects.create(
            name="Binding event",
            organization=self.org,
            created_by=self.admin,
            scheduled_at=self.now,
            state=EventState.COMPLETED,
            host=self.actor,
        )
        reconcile_event(event_id=event.pk, now=self.now)
        survey = EventSurvey.objects.get(event=event)
        self.assertEqual(survey.state, "open")
        return survey

    def publish(self, connection: OrgApiConnection | None) -> None:
        self.client.force_authenticate(self.admin)
        response = self.client.put(
            f"{self.url}{self.template['id']}/",
            self.configuration
            | {
                "expected_version": self.template["version"],
                "export_connection_id": connection.pk if connection else None,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.template = response.json()

    def submit(self, survey: EventSurvey, *, configured: bool) -> SurveyResponse:
        invitation = SurveyInvitation.objects.get(survey=survey, user=self.actor)
        self.client.force_authenticate(self.actor)
        url = f"/api/surveys/invitations/{invitation.pk}/"
        detail = self.client.get(url)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["external_delivery_configured"], configured)
        response = self.client.post(
            url + "submit/",
            {
                "revision_id": str(survey.current_revision_id),
                "answers": {
                    survey.current_revision.body["questions"][0]["id"]: "Useful event"
                },
                "confirmed": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        return SurveyResponse.objects.get(survey=survey)

    def assert_export(
        self, response: SurveyResponse, connection: OrgApiConnection, origin: str
    ) -> SurveyExport:
        export = SurveyExport.objects.get(response=response)
        self.assertEqual(export.connection_id, connection.pk)
        self.assertEqual(export.destination_origin, origin)
        self.assertEqual(export.destination_organization_id, self.org.pk)
        self.assertEqual(export.remote_organization_id, str(self.org.pk))
        self.assertEqual(
            export.destination_path,
            f"/api/v1/organizations/{self.org.pk}/survey-responses",
        )
        self.assertEqual(export.state, "held")
        return export

    def test_removing_future_binding_preserves_existing_instance_export(self) -> None:
        existing = self.materialize()
        self.publish(None)
        future = self.materialize()

        response = self.submit(existing, configured=True)
        self.assert_export(
            response, self.connection_a, "https://receiver-a.example:443"
        )
        response = self.submit(future, configured=False)
        self.assertFalse(SurveyExport.objects.filter(response=response).exists())

    def test_switching_future_binding_preserves_existing_instance_export(self) -> None:
        existing = self.materialize()
        self.publish(self.connection_b)
        future = self.materialize()

        response = self.submit(existing, configured=True)
        self.assert_export(
            response, self.connection_a, "https://receiver-a.example:443"
        )
        response = self.submit(future, configured=True)
        self.assert_export(
            response, self.connection_b, "https://receiver-b.example:443"
        )

    def test_adding_future_binding_does_not_export_existing_unbound_instance(
        self,
    ) -> None:
        self.publish(None)
        existing = self.materialize()
        self.publish(self.connection_b)
        future = self.materialize()

        response = self.submit(existing, configured=False)
        self.assertFalse(SurveyExport.objects.filter(response=response).exists())
        response = self.submit(future, configured=True)
        self.assert_export(
            response, self.connection_b, "https://receiver-b.example:443"
        )

    def test_origin_drift_retains_original_intent_after_future_republication(
        self,
    ) -> None:
        existing = self.materialize()
        self.publish(self.connection_b)
        self.connection_a.outbound_base_url = "https://changed.example"
        self.connection_a.config_version += 1
        self.connection_a.save()

        response = self.submit(existing, configured=True)
        export = self.assert_export(
            response, self.connection_a, "https://receiver-a.example:443"
        )
        self.assertEqual(export.last_reason, "destination_changed")
