from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from events.models import Event
from org.models import Organization, OrgApiConnection
from surveys.models import EventSurvey, SurveyResponse, SurveyRevision, SurveyTemplate
from surveys.tests.test_templates import body_data


class ExportData:
    user: CustomUser
    org: Organization
    event: Event
    connection: OrgApiConnection
    template: SurveyTemplate
    survey: EventSurvey
    revision: SurveyRevision
    response: SurveyResponse

    def setUp(self) -> None:
        self.user = CustomUser.objects.create(username="survey-export-admin")
        self.org = Organization.objects.create(name="Survey export", owner=self.user)
        self.event = Event.objects.create(
            organization=self.org, name="Feedback event", scheduled_at=timezone.now()
        )
        self.connection = OrgApiConnection.objects.create(
            organization=self.org,
            name="Survey receiver",
            outbound_base_url="https://receiver.example",
        )
        self.template = SurveyTemplate.objects.create(
            organization=self.org,
            export_connection=self.connection,
            export_destination={
                "origin": "https://receiver.example:443",
                "path": "/api/organizations/42/surveys/",
                "remote_organization_id": "42",
            },
        )
        self.survey = EventSurvey.objects.create(
            organization=self.org,
            event=self.event,
            template=self.template,
            export_connection=self.connection,
            export_destination=self.template.export_destination,
        )
        self.revision = SurveyRevision.objects.create(
            survey=self.survey, body=body_data()
        )
        self.survey.current_revision = self.revision
        self.survey.save()
        self.response = SurveyResponse.objects.create(
            survey=self.survey,
            revision=self.revision,
            answers={self.revision.body["questions"][0]["id"]: "Useful event"},
        )


class ExportSetup(ExportData, TestCase):
    pass
