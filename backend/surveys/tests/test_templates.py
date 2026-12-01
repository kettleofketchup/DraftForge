import os
import subprocess
import sys
from typing import Any
from uuid import uuid4

from django.core.exceptions import (
    PermissionDenied,
)
from django.core.exceptions import (
    ValidationError as DjangoValidationError,
)
from django.test import SimpleTestCase, TestCase
from pydantic import ValidationError

from app.models import CustomUser
from org.models import Organization
from surveys.models import EventSurvey, SurveyRevision, SurveyTemplate
from surveys.schemas import QuestionnaireBody, SurveyTiming, validate_answers
from surveys.services.templates import publish_event_revision, publish_template
from surveys.types import SurveyConflict


def body_data() -> dict[str, Any]:
    return {
        "title": "Event feedback",
        "description": "",
        "questions": [
            {
                "id": str(uuid4()),
                "type": "short_text",
                "label": "What worked?",
                "description": "",
                "required": True,
                "options": [],
            }
        ],
    }


class ValidationTests(SimpleTestCase):
    def test_schema_imports_without_django(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "DJANGO_SETTINGS_MODULE"}
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; import surveys.schemas; assert 'django' not in sys.modules",
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_validation_limits(self) -> None:
        for patch in (
            {"title": ""},
            {"title": "x" * 201},
            {"description": "x" * 2001},
            {"questions": []},
            {"extra": True},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValidationError):
                QuestionnaireBody.model_validate(body_data() | patch)
        for patch in (
            {"delay_seconds": True},
            {"delay_seconds": -1},
            {"delay_seconds": 2592001},
            {"window_seconds": 86399},
            {"window_seconds": 7776001},
            {"window_seconds": "604800"},
            {"reminder_after_seconds": 0},
            {"reminder_after_seconds": 604800},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValidationError):
                SurveyTiming.model_validate(patch)
        SurveyTiming(
            delay_seconds=2592000, window_seconds=7776000, reminder_after_seconds=None
        )
        data = body_data()
        question = data["questions"][0]
        for patch in (
            {"label": ""},
            {"label": "x" * 501},
            {"description": "x" * 2001},
            {"options": [{"id": str(uuid4()), "label": "x"}]},
            {"min": 0},
            {"required": "true"},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValidationError):
                QuestionnaireBody.model_validate(
                    data | {"questions": [question | patch]}
                )
        with self.assertRaises(ValidationError):
            QuestionnaireBody.model_validate(data | {"questions": [question, question]})
        with self.assertRaises(ValidationError):
            QuestionnaireBody.model_validate(
                data
                | {"questions": [question | {"id": str(uuid4())} for _ in range(51)]}
            )

    def test_choice_and_answer_limits(self) -> None:
        data = body_data()
        q = data["questions"][0]
        options = [
            {"id": str(uuid4()), "label": "Good"},
            {"id": str(uuid4()), "label": "Other"},
        ]
        for opts in (
            [],
            options[:1],
            [options[0], options[0]],
            [options[0] | {"label": "x" * 201}, options[1]],
            [{"id": str(uuid4()), "label": "x"} for _ in range(51)],
        ):
            with self.subTest(opts=opts), self.assertRaises(ValidationError):
                QuestionnaireBody.model_validate(
                    data
                    | {"questions": [q | {"type": "single_choice", "options": opts}]}
                )
        for kind, good, bad in (
            ("short_text", "x" * 500, ["x" * 501, 1, True, None]),
            ("long_text", "x" * 10000, ["x" * 10001]),
            ("rating", 5, [True, 0, 6, "3"]),
            ("single_choice", options[0]["id"], [str(uuid4()), "bad"]),
            (
                "multiple_choice",
                [options[0]["id"]],
                [[options[0]["id"]] * 2, [str(uuid4())], options[0]["id"]],
            ),
        ):
            body = QuestionnaireBody.model_validate(
                data
                | {
                    "questions": [
                        q
                        | {"type": kind, "options": options if "choice" in kind else []}
                    ]
                }
            )
            self.assertEqual(validate_answers(body, {q["id"]: good}), {q["id"]: good})
            for answer in bad:
                with (
                    self.subTest(kind=kind, answer=answer),
                    self.assertRaises(ValueError),
                ):
                    validate_answers(body, {q["id"]: answer})
            with self.assertRaises(ValueError):
                validate_answers(body, {})
            with self.assertRaises(ValueError):
                validate_answers(body, {q["id"]: good, str(uuid4()): "unknown"})


class PublicationTests(TestCase):
    def setUp(self) -> None:
        self.admin = CustomUser.objects.create(username="survey-admin")
        self.org = Organization.objects.create(name="Survey org", owner=self.admin)
        self.body = QuestionnaireBody.model_validate(body_data())

    def publish(self, body: QuestionnaireBody, **kwargs: Any) -> SurveyTemplate:
        return publish_template(
            organization_id=self.org.pk,
            actor=self.admin,
            body=body,
            audience="staff",
            timing=SurveyTiming(),
            **kwargs,
        )

    def test_revision_immutable_and_publish_cas(self) -> None:
        template = self.publish(self.body)
        self.assertFalse(template.enabled)
        self.assertFalse(template.default_selected)
        survey = EventSurvey.objects.create(
            organization=self.org, template=template, event_name="Historical event"
        )
        revision = SurveyRevision.objects.create(
            survey=survey, body=self.body.model_dump(mode="json")
        )
        survey.current_revision = revision
        survey.save()
        changed = self.body.model_dump(mode="json")
        changed["questions"][0]["label"] = "A clearer label"
        updated = publish_event_revision(
            survey_id=survey.pk,
            actor=self.admin,
            body=QuestionnaireBody.model_validate(changed),
            expected_revision=revision.pk,
        )
        revision.refresh_from_db()
        self.assertEqual(revision.body, self.body.model_dump(mode="json"))
        self.assertNotEqual(updated.current_revision_id, revision.pk)
        with self.assertRaises(SurveyConflict):
            publish_event_revision(
                survey_id=survey.pk,
                actor=self.admin,
                body=self.body,
                expected_revision=revision.pk,
            )
        revision.body = changed
        with self.assertRaises(DjangoValidationError):
            revision.save()
        with self.assertRaises(DjangoValidationError):
            SurveyRevision.objects.filter(pk=revision.pk).update(body=changed)

    def test_immutable_revision_cannot_be_reparented(self) -> None:
        first = self.publish(self.body)
        second = self.publish(self.body)
        with self.assertRaises(DjangoValidationError):
            SurveyRevision.objects.filter(pk=first.current_revision_id).update(
                template=second
            )

    def test_explicit_primary_key_cannot_overwrite_revision(self) -> None:
        template = self.publish(self.body)
        changed = self.body.model_dump(mode="json") | {"title": "Replacement"}
        with self.assertRaises(DjangoValidationError):
            SurveyRevision(
                id=template.current_revision_id, template=template, body=changed
            ).save()
        template.current_revision.refresh_from_db()
        self.assertEqual(template.current_revision.body["title"], "Event feedback")

    def test_option_semantic_intent_replaces_only_marked_option(self) -> None:
        data = body_data()
        options = [
            {"id": str(uuid4()), "label": "Good"},
            {"id": str(uuid4()), "label": "Other"},
        ]
        data["questions"][0].update(type="single_choice", options=options)
        body = QuestionnaireBody.model_validate(data)
        template = self.publish(body)
        template = self.publish(
            body,
            template_id=template.pk,
            semantic_change_ids={body.questions[0].options[0].id},
        )
        question = template.current_revision.body["questions"][0]
        self.assertEqual(question["id"], data["questions"][0]["id"])
        self.assertNotEqual(question["options"][0]["id"], options[0]["id"])
        self.assertEqual(question["options"][1]["id"], options[1]["id"])

    def test_semantic_intent_and_type_changes_get_fresh_ids(self) -> None:
        template = self.publish(self.body)
        old_id = self.body.questions[0].id
        changed = self.body.model_dump(mode="json")
        changed["questions"][0]["type"] = "long_text"
        template = self.publish(
            QuestionnaireBody.model_validate(changed), template_id=template.pk
        )
        self.assertNotEqual(
            template.current_revision.body["questions"][0]["id"], str(old_id)
        )
        same = QuestionnaireBody.model_validate(template.current_revision.body)
        template = self.publish(
            same, template_id=template.pk, semantic_change_ids={same.questions[0].id}
        )
        self.assertNotEqual(
            template.current_revision.body["questions"][0]["id"],
            str(same.questions[0].id),
        )

    def test_only_org_admin_publishes(self) -> None:
        outsider = CustomUser.objects.create(username="survey-outsider")
        self.org.staff.add(outsider)
        with self.assertRaises(PermissionDenied):
            publish_template(
                organization_id=self.org.pk,
                actor=outsider,
                body=self.body,
                audience="staff",
                timing=SurveyTiming(),
            )
