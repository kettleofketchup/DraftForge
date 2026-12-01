from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from threading import Event as ThreadEvent
from unittest.mock import patch

from django.db import close_old_connections, connection
from django.test import TransactionTestCase

from surveys.models import EventSurvey, SurveyExport, SurveyInvitation, SurveyResponse
from surveys.schemas import QuestionnaireBody
from surveys.services import submissions
from surveys.services.lifecycle import close_survey
from surveys.services.templates import publish_event_revision
from surveys.tests.test_submissions import RespondentFixture
from surveys.tests.test_templates import body_data
from surveys.types import SurveyConflict


class SubmissionConcurrencyTests(TransactionTestCase):
    setUp = RespondentFixture.setUp
    bind_export = RespondentFixture.bind_export

    def worker(self, operation: str) -> str:
        close_old_connections()
        try:
            connection.ensure_connection()
            connection.transaction_mode = "DEFERRED"
            if operation == "submit":
                return submissions.submit_response(
                    invitation_id=self.invitation.pk,
                    actor=self.actor,
                    revision_id=self.revision.pk,
                    answers=self.answers,
                    confirmed=True,
                    now=self.now,
                ).status
            if operation == "publish":
                publish_event_revision(
                    survey_id=self.survey.pk,
                    actor=self.admin,
                    body=QuestionnaireBody.model_validate(body_data()),
                    expected_revision=self.revision.pk,
                )
            elif operation == "deadline":
                EventSurvey.objects.filter(pk=self.survey.pk).update(closes_at=self.now)
            else:
                close_survey(survey_id=self.survey.pk, actor=self.admin, now=self.now)
            return "ok"
        except SurveyConflict:
            return "conflict"
        finally:
            close_old_connections()

    def test_independent_sqlite_submissions_commit_once(self) -> None:
        self.assertEqual(connection.vendor, "sqlite")
        self.assertFalse(connection.is_in_memory_db())
        self.bind_export()
        barrier = Barrier(2)
        original = submissions._guard

        def guard(*args: object) -> bool:
            barrier.wait(timeout=20)
            return original(*args)

        with (
            patch.object(submissions, "_guard", side_effect=guard),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            first = pool.submit(self.worker, "submit")
            second = pool.submit(self.worker, "submit")
            self.assertCountEqual(
                [first.result(timeout=30), second.result(timeout=30)],
                ["submitted", "already_submitted"],
            )
        self.assertEqual(SurveyResponse.objects.count(), 1)
        self.assertEqual(SurveyExport.objects.count(), 1)
        self.assertTrue(SurveyInvitation.objects.get(pk=self.invitation.pk).submitted)

    def test_submit_wins_before_publication_and_close(self) -> None:
        self.bind_export()
        held = ThreadEvent()
        release = ThreadEvent()
        attempted = ThreadEvent()
        original = submissions._guard

        def guard(*args: object) -> bool:
            result = original(*args)
            held.set()
            self.assertTrue(release.wait(timeout=20))
            return result

        def publish_then_close() -> tuple[str, str]:
            attempted.set()
            return self.worker("publish"), self.worker("close")

        with (
            patch.object(submissions, "_guard", side_effect=guard),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            submit = pool.submit(self.worker, "submit")
            self.assertTrue(held.wait(timeout=20))
            edit = pool.submit(publish_then_close)
            self.assertTrue(attempted.wait(timeout=20))
            release.set()
            self.assertEqual(submit.result(timeout=30), "submitted")
            self.assertEqual(edit.result(timeout=30), ("ok", "ok"))
        self.assertEqual(SurveyResponse.objects.get().revision_id, self.revision.pk)
        self.assertEqual(SurveyExport.objects.count(), 1)
        self.survey.refresh_from_db()
        self.assertEqual(self.survey.state, "closed")
        self.assertNotEqual(self.survey.current_revision_id, self.revision.pk)

    def test_publication_and_close_win_before_submit_write(self) -> None:
        for operation in ("publish", "deadline", "close"):
            with self.subTest(operation=operation):
                self.survey.refresh_from_db()
                self.revision = self.survey.current_revision
                self.answers = {self.revision.body["questions"][0]["id"]: "Reviewed"}
                reached = ThreadEvent()
                release = ThreadEvent()
                original = submissions._guard

                def guard(*args: object) -> bool:
                    reached.set()
                    self.assertTrue(release.wait(timeout=20))
                    return original(*args)

                with (
                    patch.object(submissions, "_guard", side_effect=guard),
                    ThreadPoolExecutor(max_workers=2) as pool,
                ):
                    submit = pool.submit(self.worker, "submit")
                    self.assertTrue(reached.wait(timeout=20))
                    self.assertEqual(
                        pool.submit(self.worker, operation).result(timeout=30), "ok"
                    )
                    release.set()
                    self.assertEqual(submit.result(timeout=30), "conflict")
                self.assertEqual(SurveyResponse.objects.count(), 0)
                self.assertEqual(SurveyExport.objects.count(), 0)
