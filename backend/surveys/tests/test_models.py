from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from events.models import Event
from org.models import Organization
from surveys.models import (
    EventSurvey,
    EventSurveySelectionState,
    SurveyDraft,
    SurveyExport,
    SurveyInvitation,
    SurveyResponse,
    SurveyRevision,
    SurveyTemplate,
)
from surveys.schemas import QuestionnaireBody
from surveys.tests.test_templates import body_data


class PersistenceTests(TestCase):
    def setUp(self) -> None:
        self.user = CustomUser.objects.create(username="survey-recipient")
        self.org = Organization.objects.create(name="Surveys")
        self.event = Event.objects.create(
            organization=self.org, name="Survey event", scheduled_at=timezone.now()
        )
        self.template = SurveyTemplate.objects.create(organization=self.org)
        self.survey = EventSurvey.objects.create(
            organization=self.org,
            event=self.event,
            template=self.template,
            event_name=self.event.name,
        )
        data = body_data()
        data["questions"][0]["required"] = False
        self.revision = SurveyRevision.objects.create(
            survey=self.survey,
            body=QuestionnaireBody.model_validate(data).model_dump(mode="json"),
        )
        self.survey.current_revision = self.revision
        self.survey.save()

    def test_constraints_and_no_identity_relations(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            EventSurvey.objects.create(
                organization=self.org, event=self.event, template=self.template
            )
        invitation = SurveyInvitation.objects.create(survey=self.survey, user=self.user)
        with self.assertRaises(IntegrityError), transaction.atomic():
            SurveyInvitation.objects.create(survey=self.survey, user=self.user)
        SurveyDraft.objects.create(
            invitation=invitation, revision=self.revision, answers={}
        )
        for model in (SurveyResponse, SurveyExport):
            names = {f.name for f in model._meta.get_fields()}
            self.assertFalse(
                names
                & {
                    "user",
                    "invitation",
                    "draft",
                    "dm",
                    "recipient_group",
                    "submitted_at",
                }
            )
        response_names = {f.name for f in SurveyResponse._meta.fields}
        self.assertFalse(response_names & {"created_at", "updated_at"})
        self.assertEqual(self.survey.pk.version, 4)
        EventSurveySelectionState.objects.create(event=self.event)
        with self.assertRaises(IntegrityError), transaction.atomic():
            EventSurveySelectionState.objects.create(event=self.event)
        with self.assertRaises(IntegrityError), transaction.atomic():
            SurveyRevision.objects.create(body=self.revision.body)

    def test_user_deletion_collects_drafts_and_preserves_answers(self) -> None:
        admin = CustomUser.objects.create_user(
            username="survey-delete-admin", is_staff=True, is_superuser=True
        )
        api = APIClient()
        api.force_authenticate(admin)
        self.client.force_login(admin)
        response = SurveyResponse.objects.create(
            survey=self.survey, revision=self.revision, answers={}
        )
        for route in ("model", "queryset", "api", "admin"):
            with self.subTest(route=route):
                victim = CustomUser.objects.create_user(username=f"delete-{route}")
                user_id = victim.pk
                invitation = SurveyInvitation.objects.create(
                    survey=self.survey, user=victim
                )
                SurveyDraft.objects.create(
                    invitation=invitation, revision=self.revision, answers={}
                )
                if route == "model":
                    victim.delete()
                elif route == "queryset":
                    CustomUser.objects.filter(pk=user_id).delete()
                elif route == "api":
                    deleted = api.delete(reverse("users-detail", args=[user_id]))
                    self.assertEqual(deleted.status_code, 204, deleted.content)
                else:
                    url = reverse("admin:app_customuser_delete", args=[user_id])
                    confirmation = self.client.get(url)
                    self.assertEqual(confirmation.status_code, 200)
                    self.assertContains(confirmation, str(invitation.pk))
                    self.assertEqual(confirmation.context["protected"], [])
                    deleted = self.client.post(url, {"post": "yes"})
                    self.assertEqual(deleted.status_code, 302, deleted.content)
                self.assertFalse(CustomUser.objects.filter(pk=user_id).exists())
                self.assertFalse(
                    SurveyInvitation.objects.filter(pk=invitation.pk).exists()
                )
                self.assertFalse(
                    SurveyDraft.objects.filter(invitation_id=invitation.pk).exists()
                )
                self.assertTrue(SurveyResponse.objects.filter(pk=response.pk).exists())
                self.assertTrue(
                    SurveyRevision.objects.filter(pk=self.revision.pk).exists()
                )
                self.assertTrue(EventSurvey.objects.filter(pk=self.survey.pk).exists())

    def test_event_deletion_keeps_history(self) -> None:
        response = SurveyResponse.objects.create(
            survey=self.survey,
            revision=self.revision,
            answers={},
            event_name="Original name",
            template_title="Original title",
        )
        self.event.delete()
        self.survey.refresh_from_db()
        self.assertIsNone(self.survey.event_id)
        self.assertEqual(
            SurveyResponse.objects.get(pk=response.pk).event_name, "Original name"
        )
