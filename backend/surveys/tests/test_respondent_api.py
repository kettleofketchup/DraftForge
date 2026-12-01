from uuid import uuid4

from rest_framework.test import APIClient

from surveys.api_schemas import InvitationResult
from surveys.models import SurveyDraft
from surveys.schemas import QuestionnaireBody
from surveys.services.templates import publish_event_revision
from surveys.tests.test_submissions import RespondentFixture
from surveys.tests.test_templates import body_data


class RespondentApiTests(RespondentFixture):
    def setUp(self) -> None:
        super().setUp()
        self.client = APIClient()
        self.base = f"/api/surveys/invitations/{self.invitation.pk}/"

    def test_authentication_and_owner_only(self) -> None:
        self.assertIn(self.client.get("/api/surveys/me/").status_code, (401, 403))
        for suffix, method in (("", "get"), ("draft/", "put"), ("submit/", "post")):
            self.assertIn(
                getattr(self.client, method)(
                    self.base + suffix, {}, format="json"
                ).status_code,
                (401, 403),
            )
        self.event.helpers.add(self.admin)
        self.client.force_authenticate(self.admin)
        for suffix, method in (("", "get"), ("draft/", "put"), ("submit/", "post")):
            response = getattr(self.client, method)(
                self.base + suffix, {}, format="json"
            )
            unknown = getattr(self.client, method)(
                f"/api/surveys/invitations/{uuid4()}/" + suffix, {}, format="json"
            )
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json(), unknown.json())

    def test_private_draft_and_receipt_allowlists(self) -> None:
        self.client.force_authenticate(self.actor)
        pending = self.client.get("/api/surveys/me/")
        self.assertEqual(pending.status_code, 200)
        self.assertEqual(len(pending.json()), 1)
        detail = self.client.get(self.base)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail["Cache-Control"], "private, no-store")
        parsed = InvitationResult.model_validate(detail.json())
        self.assertEqual(parsed.invitation_id, self.invitation.pk)
        self.assertEqual(set(detail.json()), set(InvitationResult.model_fields))
        self.assertNotIn("user", detail.json())
        self.assertNotIn("response_id", detail.json())
        payload = {"revision_id": str(self.revision.pk), "answers": self.answers}
        self.assertEqual(
            self.client.put(self.base + "draft/", payload, format="json").status_code,
            200,
        )
        detail = self.client.get(self.base).json()
        self.assertEqual(detail["draft"]["answers"], self.answers)
        response = self.client.post(
            self.base + "submit/", {**payload, "confirmed": True}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "submitted"})
        self.assertEqual(
            self.client.post(
                self.base + "submit/", {**payload, "confirmed": True}, format="json"
            ).json(),
            {"status": "already_submitted"},
        )
        self.assertEqual(self.client.get("/api/surveys/me/").json(), [])

    def test_stale_revision_conflict_preserves_private_work(self) -> None:
        self.client.force_authenticate(self.actor)
        payload = {"revision_id": str(self.revision.pk), "answers": self.answers}
        self.client.put(self.base + "draft/", payload, format="json")
        publish_event_revision(
            survey_id=self.survey.pk,
            actor=self.admin,
            body=QuestionnaireBody.model_validate(body_data()),
            expected_revision=self.revision.pk,
        )
        response = self.client.post(
            self.base + "submit/", {**payload, "confirmed": True}, format="json"
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"code": "survey_revision_changed"})
        self.assertEqual(SurveyDraft.objects.get().answers, self.answers)

    def test_invalid_request_is_safe(self) -> None:
        self.client.force_authenticate(self.actor)
        response = self.client.post(
            self.base + "submit/",
            {
                "revision_id": str(self.revision.pk),
                "answers": self.answers,
                "confirmed": "true",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("Useful event", str(response.json()))
