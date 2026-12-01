from collections.abc import Callable
from typing import Any
from unittest.mock import patch
from uuid import UUID, uuid4

from django.db import connection as database
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from surveys.models import SurveyExport, SurveyResponse
from surveys.schemas import QuestionnaireBody
from surveys.services.templates import publish_event_revision
from surveys.tests.test_submissions import RespondentFixture
from surveys.tests.test_templates import body_data


class ResultsPrivacyTests(RespondentFixture):
    client: APIClient
    base: str

    def setUp(self) -> None:
        super().setUp()
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.base = f"/api/surveys/{self.survey.pk}/"

    def test_individual_records_random_uuid_cursor_and_exact_allowlist(self) -> None:
        self.submit()
        first = SurveyResponse.objects.get()
        for value in (1, 2, 3):
            SurveyResponse.objects.create(
                id=UUID(int=value),
                survey=self.survey,
                revision=self.revision,
                answers=self.answers,
                event_name="Historical event",
                template_title="Historical survey",
            )
        page = self.client.get(self.base + "results/?limit=2")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page["Cache-Control"], "private, no-store")
        data = page.json()
        self.assertEqual(set(data), {"responses", "next_cursor"})
        self.assertEqual(
            [row["response_id"] for row in data["responses"]],
            [str(UUID(int=1)), str(UUID(int=2))],
        )
        self.assertEqual(
            set(data["responses"][0]),
            {
                "response_id",
                "revision_id",
                "questionnaire",
                "answers",
                "event_name",
                "template_title",
            },
        )
        next_page = self.client.get(
            self.base + "results/", {"limit": 2, "cursor": data["next_cursor"]}
        ).json()
        self.assertEqual(
            [row["response_id"] for row in next_page["responses"]],
            [str(UUID(int=3)), str(first.pk)],
        )
        self.assertIsNone(next_page["next_cursor"])
        self.assertNotIn(self.actor.username, str(data))

    def test_revision_separated_aggregates_and_retained_labels(self) -> None:
        self.submit()
        new_body = body_data()
        new_body["questions"][0].update(type="rating", label="Rating")
        publish_event_revision(
            survey_id=self.survey.pk,
            actor=self.admin,
            body=QuestionnaireBody.model_validate(new_body),
            expected_revision=self.revision.pk,
        )
        self.survey.refresh_from_db()
        question_id = self.survey.current_revision.body["questions"][0]["id"]
        SurveyResponse.objects.create(
            survey=self.survey,
            revision=self.survey.current_revision,
            answers={question_id: 5},
            event_name="Historical",
            template_title="History",
        )
        summary = self.client.get(self.base + "summary/")
        self.assertEqual(summary.status_code, 200)
        data = summary.json()
        self.assertEqual(data["response_count"], 2)
        self.assertEqual(len(data["revisions"]), 2)
        old = next(
            row
            for row in data["revisions"]
            if row["revision_id"] == str(self.revision.pk)
        )
        new = next(
            row
            for row in data["revisions"]
            if row["revision_id"] == str(self.survey.current_revision_id)
        )
        self.assertEqual(old["questions"][0]["answered_count"], 1)
        self.assertEqual(old["questions"][0]["distribution"], {})
        self.assertEqual(new["questions"][0]["distribution"], {"5": 1})
        self.assertNotIn("Useful event", str(data))
        self.event.delete()
        result = self.client.get(self.base + "results/")
        self.assertEqual(result.status_code, 200)
        self.assertIn("Survey event", str(result.json()))

    def test_revision_published_between_summary_reads_is_not_lost_or_mixed(
        self,
    ) -> None:
        self.submit()
        published = False
        new_body = QuestionnaireBody.model_validate(body_data())

        def interleave(
            execute: Callable[..., Any],
            sql: str,
            params: Any,
            many: bool,
            context: dict[str, Any],
        ) -> Any:
            nonlocal published
            if (
                not published
                and sql.startswith("SELECT")
                and 'FROM "surveys_surveyresponse"' in sql
            ):
                published = True
                survey = publish_event_revision(
                    survey_id=self.survey.pk,
                    actor=self.admin,
                    body=new_body,
                    expected_revision=self.revision.pk,
                )
                SurveyResponse.objects.create(
                    survey=survey,
                    revision=survey.current_revision,
                    answers={str(new_body.questions[0].id): "New version answer"},
                )
            return execute(sql, params, many, context)

        with database.execute_wrapper(interleave):
            response = self.client.get(self.base + "summary/")
        self.assertTrue(published)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["response_count"], 2)
        self.assertEqual(
            sorted(row["response_count"] for row in response.json()["revisions"]),
            [1, 1],
        )

    def test_choice_and_rating_distributions_never_summarize_text(self) -> None:
        self.draft()
        questions = []
        answers = {}
        for kind in (
            "short_text",
            "long_text",
            "single_choice",
            "multiple_choice",
            "rating",
        ):
            question = body_data()["questions"][0]
            question.update(type=kind, required=False)
            if kind in {"single_choice", "multiple_choice"}:
                question["options"] = [
                    {"id": str(uuid4()), "label": label}
                    for label in ("First", "Second")
                ]
                answers[question["id"]] = (
                    question["options"][0]["id"]
                    if kind == "single_choice"
                    else [option["id"] for option in question["options"]]
                )
            else:
                answers[question["id"]] = (
                    4 if kind == "rating" else "Do not summarize my private text"
                )
            questions.append(question)
        body = QuestionnaireBody.model_validate(
            {"title": "All question types", "questions": questions}
        )
        publish_event_revision(
            survey_id=self.survey.pk,
            actor=self.admin,
            body=body,
            expected_revision=self.revision.pk,
        )
        self.survey.refresh_from_db()
        SurveyResponse.objects.create(
            survey=self.survey, revision=self.survey.current_revision, answers=answers
        )
        self.org.admins.add(self.actor)
        self.client.force_authenticate(self.actor)
        with CaptureQueriesContext(database) as queries:
            response = self.client.get(self.base + "summary/")
        self.assertEqual(response.status_code, 200)
        summary = next(
            row
            for row in response.json()["revisions"]
            if row["revision_id"] == str(self.survey.current_revision_id)
        )
        for question, result in zip(questions, summary["questions"], strict=True):
            self.assertEqual(result["answered_count"], 1)
            if question["type"] in {"short_text", "long_text"}:
                self.assertEqual(result["distribution"], {})
            elif question["type"] == "rating":
                self.assertEqual(result["distribution"], {"4": 1})
            elif question["type"] == "single_choice":
                self.assertEqual(
                    result["distribution"], {question["options"][0]["id"]: 1}
                )
            else:
                self.assertEqual(
                    result["distribution"],
                    {option["id"]: 1 for option in question["options"]},
                )
        self.assertNotIn("Do not summarize", str(response.json()))
        self.assertNotIn(str(self.invitation.pk), str(response.json()))
        self.assertNotIn(self.actor.username, str(response.json()))
        self.assertLessEqual(len(queries), 9)
        invitation_sql = [
            row["sql"]
            for row in queries
            if 'FROM "surveys_surveyinvitation"' in row["sql"]
        ]
        self.assertEqual(len(invitation_sql), 2)
        for sql in invitation_sql:
            self.assertNotIn('"user_id"', sql)
        self.assertFalse(any("surveys_surveydraft" in row["sql"] for row in queries))

    def test_reject_identity_time_group_filters_and_invalid_pagination(self) -> None:
        for suffix in ("results/", "summary/", "deliveries/"):
            for key in (
                "user_id",
                "submitted",
                "group",
                "submitted_at",
                "after",
                "ordering",
                "invitation_id",
            ):
                with self.subTest(suffix=suffix, key=key):
                    response = self.client.get(self.base + suffix, {key: self.actor.pk})
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(
                        response.json(), {"code": "survey_invalid_request"}
                    )
        for params in (
            {"limit": 101},
            {"limit": 0},
            {"limit": "true"},
            {"cursor": "bad"},
        ):
            self.assertEqual(
                self.client.get(self.base + "results/", params).status_code, 400
            )

    def test_delivery_query_does_not_read_payload_or_credential(self) -> None:
        self.bind_export()
        self.submit()
        with CaptureQueriesContext(database) as queries:
            response = self.client.get(self.base + "deliveries/")
        self.assertEqual(response.status_code, 200)
        selects = [
            row["sql"] for row in queries if 'FROM "surveys_surveyexport"' in row["sql"]
        ]
        self.assertEqual(len(selects), 1)
        self.assertNotIn('"payload"', selects[0])
        self.assertNotIn('"outbound_credential_ciphertext"', selects[0])
        self.assertLessEqual(len(queries), 5)

    def test_delivery_recovery_is_opaque_and_version_checked(self) -> None:
        connection = self.bind_export()
        connection.enabled = connection.survey_push_enabled = True
        connection.outbound_authorizer = self.admin
        connection.survey_push_config = {
            "path": "/api/organizations/{org_id}/surveys/",
            "remote_organization_id": "42",
        }
        connection.save()
        self.submit()
        row = SurveyExport.objects.get()
        SurveyExport.objects.filter(pk=row.pk).update(
            last_reason="remote diagnostic containing private data"
        )
        response = self.client.get(self.base + "deliveries/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(set(data), {"deliveries", "next_cursor"})
        delivery = data["deliveries"][0]
        self.assertEqual(
            set(delivery),
            {"delivery_id", "state", "reason", "connection_id", "config_version"},
        )
        self.assertEqual(delivery["reason"], "delivery_unavailable")
        self.assertNotIn("Useful event", str(data))
        self.assertNotIn("remote diagnostic", str(data))
        url = self.base + f"deliveries/{row.delivery_id}/resume/"
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 400)
        response = self.client.post(
            url,
            {"expected_config_version": connection.config_version + 1},
            format="json",
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"code": "configuration_changed"})
        response = self.client.post(
            url, {"expected_config_version": connection.config_version}, format="json"
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {"code": "survey_writeback_unavailable"})
        with patch(
            "surveys.delivery.export.survey_export_available", return_value=True
        ):
            response = self.client.post(
                url,
                {"expected_config_version": connection.config_version},
                format="json",
            )
        self.assertEqual(response.status_code, 200)
        row.refresh_from_db()
        self.assertEqual(row.state, "pending")
        self.assertEqual(row.config_version, connection.config_version)
        self.assertEqual(
            self.client.post(
                self.base + f"deliveries/{uuid4()}/resume/",
                {"expected_config_version": 1},
                format="json",
            ).status_code,
            404,
        )
