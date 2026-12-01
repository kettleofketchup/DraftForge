from unittest.mock import patch
from uuid import uuid4

from django.db import OperationalError, connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from app.models import CustomUser
from events.constants import EventState
from events.models import Event
from org.models import Organization, OrgApiConnection
from surveys.models import (
    EventSurvey,
    SurveyDraft,
    SurveyExport,
    SurveyInvitation,
    SurveyResponse,
)
from surveys.schemas import QuestionnaireBody, SurveyTiming
from surveys.services import submissions
from surveys.services.lifecycle import reconcile_event
from surveys.services.templates import publish_event_revision, publish_template
from surveys.tests.test_templates import body_data
from surveys.types import SurveyConflict


class RespondentFixture(TestCase):
    def setUp(self) -> None:
        self.now = timezone.now()
        self.actor = CustomUser.objects.create_user(username="survey-respondent")
        self.admin = CustomUser.objects.create_user(username="survey-admin")
        self.org = Organization.objects.create(name="Survey org", owner=self.admin)
        self.event = Event.objects.create(
            name="Survey event",
            organization=self.org,
            created_by=self.admin,
            scheduled_at=self.now,
            state=EventState.COMPLETED,
            host=self.actor,
        )
        self.template = publish_template(
            organization_id=self.org.pk,
            actor=self.admin,
            body=QuestionnaireBody.model_validate(body_data()),
            audience="staff",
            timing=SurveyTiming(),
        )
        self.template.enabled = self.template.default_selected = True
        self.template.save()
        reconcile_event(event_id=self.event.pk, now=self.now)
        self.survey = EventSurvey.objects.get(event=self.event)
        self.invitation = SurveyInvitation.objects.get(
            survey=self.survey, user=self.actor
        )
        self.revision = self.survey.current_revision
        self.answers = {self.revision.body["questions"][0]["id"]: "Useful event"}

    def bind_export(self) -> OrgApiConnection:
        connection = OrgApiConnection.objects.create(
            organization=self.org,
            name="Receiver",
            outbound_base_url="https://receiver.example",
        )
        self.template.export_connection = connection
        self.template.export_destination = {
            "origin": "https://receiver.example:443",
            "path": "/api/organizations/42/surveys/",
            "remote_organization_id": "42",
        }
        self.template.save()
        self.survey.export_connection = connection
        self.survey.export_destination = self.template.export_destination
        self.survey.save()
        return connection

    def submit(self, **overrides: object) -> submissions.SubmissionResult:
        kwargs = dict(
            invitation_id=self.invitation.pk,
            actor=self.actor,
            revision_id=self.revision.pk,
            answers=self.answers,
            confirmed=True,
            now=self.now,
        )
        kwargs.update(overrides)
        return submissions.submit_response(**kwargs)

    def draft(self, **overrides: object) -> submissions.DraftResult:
        kwargs = dict(
            invitation_id=self.invitation.pk,
            actor=self.actor,
            revision_id=self.revision.pk,
            answers=self.answers,
            now=self.now,
        )
        kwargs.update(overrides)
        return submissions.save_draft(**kwargs)


class SubmissionTests(RespondentFixture):
    def test_incomplete_draft_and_required_confirmation(self) -> None:
        result = self.draft(answers={})
        self.assertEqual(result.answers, {})
        self.assertEqual(
            self.draft(answers={next(iter(self.answers)): ""}).answers,
            {next(iter(self.answers)): ""},
        )
        with self.assertRaises(ValueError):
            self.submit(answers={})
        with self.assertRaises(ValueError):
            self.submit(confirmed=False)
        self.assertEqual(SurveyResponse.objects.count(), 0)
        self.assertTrue(SurveyDraft.objects.filter(invitation=self.invitation).exists())

    def test_required_multichoice_can_be_empty_in_draft_only(self) -> None:
        data = body_data()
        data["questions"][0].update(
            type="multiple_choice",
            options=[
                {"id": str(uuid4()), "label": "One"},
                {"id": str(uuid4()), "label": "Two"},
            ],
        )
        publish_event_revision(
            survey_id=self.survey.pk,
            actor=self.admin,
            body=QuestionnaireBody.model_validate(data),
            expected_revision=self.revision.pk,
        )
        self.survey.refresh_from_db()
        self.revision = self.survey.current_revision
        answers = {data["questions"][0]["id"]: []}
        self.assertEqual(self.draft(answers=answers).answers, answers)
        with self.assertRaises(ValueError):
            self.submit(answers=answers)

    def test_invalid_answers(self) -> None:
        key = next(iter(self.answers))
        for answers in (
            {str(uuid4()): "unknown"},
            {key: 3},
            {key: True},
            {key: "x" * 501},
        ):
            with self.subTest(answers=answers), self.assertRaises(ValueError):
                self.submit(answers=answers)
        self.assertEqual(SurveyResponse.objects.count(), 0)

    def test_stale_submit_preserves_original_draft(self) -> None:
        self.draft()
        publish_event_revision(
            survey_id=self.survey.pk,
            actor=self.admin,
            body=QuestionnaireBody.model_validate(body_data()),
            expected_revision=self.revision.pk,
        )
        with self.assertRaisesRegex(SurveyConflict, "survey_revision_changed"):
            self.submit()
        draft = SurveyDraft.objects.get(invitation=self.invitation)
        self.assertEqual(draft.revision_id, self.revision.pk)
        self.assertEqual(draft.answers, self.answers)
        self.survey.refresh_from_db()
        answers = {
            self.survey.current_revision.body["questions"][0]["id"]: "Reviewed anew"
        }
        self.assertEqual(
            self.submit(
                revision_id=self.survey.current_revision_id, answers=answers
            ).status,
            "submitted",
        )

    def test_submit_transaction_and_lost_receipt(self) -> None:
        self.bind_export()
        self.draft()
        with patch.object(
            submissions, "queue_response_export", side_effect=RuntimeError("abort")
        ):
            with self.assertRaises(RuntimeError):
                self.submit()
        self.invitation.refresh_from_db()
        self.assertFalse(self.invitation.submitted)
        self.assertEqual(SurveyResponse.objects.count(), 0)
        self.assertEqual(SurveyExport.objects.count(), 0)
        self.assertTrue(SurveyDraft.objects.filter(invitation=self.invitation).exists())
        self.assertEqual(self.submit().model_dump(), {"status": "submitted"})
        EventSurvey.objects.filter(pk=self.survey.pk).update(state="closed")
        self.assertEqual(self.submit().model_dump(), {"status": "already_submitted"})
        self.assertEqual(SurveyResponse.objects.count(), 1)
        self.assertEqual(SurveyExport.objects.count(), 1)
        self.assertFalse(SurveyDraft.objects.exists())

    def test_event_guard_precedes_instance_cas_and_invitation_write(self) -> None:
        with CaptureQueriesContext(connection) as queries:
            self.submit()
        sql = [query["sql"] for query in queries]
        start = next(
            index for index, query in enumerate(sql) if query.startswith("SAVEPOINT")
        )
        self.assertTrue(
            sql[start + 1].startswith('UPDATE "surveys_eventsurveyselectionstate"'), sql
        )
        writes = [
            query for query in sql if query.startswith(("UPDATE", "INSERT", "DELETE"))
        ]
        self.assertTrue(writes[1].startswith('UPDATE "surveys_eventsurvey"'), writes)
        self.assertTrue(
            writes[2].startswith('UPDATE "surveys_surveyinvitation"'), writes
        )
        for field in (
            "state_version",
            "current_revision_id",
            "closes_at",
            "selection_active",
            "state",
        ):
            self.assertIn(field, writes[1])

    def test_sqlite_contention_restarts_whole_transaction(self) -> None:
        original = submissions._guard
        attempts = 0

        def guard(*args: object) -> bool:
            nonlocal attempts
            result = original(*args)
            attempts += 1
            if attempts == 1:
                raise OperationalError("database is locked")
            return result

        before = self.survey.state_version
        with patch.object(submissions, "_guard", side_effect=guard):
            self.assertEqual(self.submit().status, "submitted")
        self.survey.refresh_from_db()
        self.assertEqual(attempts, 2)
        self.assertEqual(self.survey.state_version, before + 1)
        self.assertEqual(SurveyResponse.objects.count(), 1)

    def test_submit_survives_connection_origin_drift(self) -> None:
        connection = self.bind_export()
        connection.outbound_base_url = "https://changed.example"
        connection.config_version += 1
        connection.save()
        self.assertEqual(self.submit().status, "submitted")
        export = SurveyExport.objects.get()
        self.assertEqual(export.destination_origin, "https://receiver.example:443")
        self.assertEqual(export.destination_path, "/api/organizations/42/surveys/")
        self.assertEqual(export.state, "held")
        self.assertEqual(export.response_id, SurveyResponse.objects.get().pk)
        self.invitation.refresh_from_db()
        self.assertTrue(self.invitation.submitted)

    def test_type_change_never_reinterprets_old_draft(self) -> None:
        self.draft()
        data = self.revision.body.copy()
        data["questions"] = [{**data["questions"][0], "type": "rating"}]
        publish_event_revision(
            survey_id=self.survey.pk,
            actor=self.admin,
            body=QuestionnaireBody.model_validate(data),
            expected_revision=self.revision.pk,
        )
        self.survey.refresh_from_db()
        with self.assertRaises(ValueError):
            self.submit(revision_id=self.survey.current_revision_id)
        self.assertEqual(SurveyDraft.objects.get().answers, self.answers)
        self.assertNotEqual(
            self.survey.current_revision.body["questions"][0]["id"],
            next(iter(self.answers)),
        )

    def test_unfinalized_attendee_and_suppressed_invitation_rejected(self) -> None:
        EventSurvey.objects.filter(pk=self.survey.pk).update(audience="attendees")
        with self.assertRaises(SurveyConflict):
            self.submit()
        EventSurvey.objects.filter(pk=self.survey.pk).update(audience="staff")
        SurveyInvitation.objects.filter(pk=self.invitation.pk).update(suppressed=True)
        with self.assertRaises(SurveyConflict):
            self.submit()
        self.assertEqual(SurveyResponse.objects.count(), 0)

    def test_unknown_option_and_rating_types_rejected(self) -> None:
        for kind in ("single_choice", "multiple_choice", "rating"):
            data = body_data()
            data["questions"][0]["type"] = kind
            if kind != "rating":
                data["questions"][0]["options"] = [
                    {"id": str(uuid4()), "label": "One"},
                    {"id": str(uuid4()), "label": "Two"},
                ]
            publish_event_revision(
                survey_id=self.survey.pk,
                actor=self.admin,
                body=QuestionnaireBody.model_validate(data),
                expected_revision=self.revision.pk,
            )
            self.survey.refresh_from_db()
            self.revision = self.survey.current_revision
            key = self.revision.body["questions"][0]["id"]
            value = [str(uuid4())] if kind == "multiple_choice" else str(uuid4())
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                self.submit(answers={key: value})
        for value in (True, 0, 6, "3"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.submit(answers={key: value})

    def test_deadline_paused_and_removed_eligibility(self) -> None:
        with self.assertRaises(SurveyConflict):
            self.submit(now=self.survey.closes_at)
        EventSurvey.objects.filter(pk=self.survey.pk).update(state="paused")
        with self.assertRaises(SurveyConflict):
            self.submit()
        EventSurvey.objects.filter(pk=self.survey.pk).update(state="open")
        self.event.host = None
        self.event.save(update_fields=["host"])
        with self.assertRaises(SurveyConflict):
            self.submit()
        self.assertEqual(SurveyResponse.objects.count(), 0)
