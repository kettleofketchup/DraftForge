import hashlib
import json
from uuid import uuid4

from pydantic import ValidationError

from common.safe_http.client import _render
from common.safe_http.types import SafeHttpRequest
from surveys import api_schemas
from surveys.delivery.queue import queue_response_export
from surveys.models import SurveyExport, SurveyResponse, SurveyRevision
from surveys.schemas import QuestionnaireBody
from surveys.tests.export_fixtures import ExportSetup


class ExportPayloadTests(ExportSetup):
    def test_recovery_version_is_strict_request_only_metadata(self) -> None:
        schema = api_schemas.ResumeSurveyExportBody
        for value in (0, True, "1"):
            with self.assertRaises(ValidationError):
                schema.model_validate({"expected_config_version": value})
        with self.assertRaises(ValidationError):
            schema.model_validate({"expected_config_version": 1, "answers": {}})
        self.assertEqual(
            schema(expected_config_version=1).model_dump(),
            {"expected_config_version": 1},
        )

    def test_unicode_payload_hash_matches_canonical_transport_bytes(self) -> None:
        response = SurveyResponse.objects.create(
            survey=self.survey,
            revision=self.revision,
            answers={self.revision.body["questions"][0]["id"]: "有用な会議"},
        )
        delivery_id = queue_response_export(
            response_id=response.pk, connection_id=self.connection.pk
        )
        row = SurveyExport.objects.get(delivery_id=delivery_id)
        encoded = json.dumps(
            row.payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        self.assertEqual(row.payload_hash, hashlib.sha256(encoded).hexdigest())
        self.assertNotIn(b"\\u", encoded)
        self.assertEqual(
            set(row.payload),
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
        self.assertEqual(set(row.payload["event"]), {"id", "name"})
        self.assertEqual(set(row.payload["survey"]), {"id", "template_id", "title"})
        self.assertEqual(set(row.payload["revision"]), {"id", "questionnaire"})

    def test_maximum_unicode_revisions_fit_survey_budget(self) -> None:
        for kind in ("long_text", "multiple_choice"):
            questions = []
            answers = {}
            for _ in range(50):
                qid = str(uuid4())
                options = (
                    [{"id": str(uuid4()), "label": "界" * 200} for _ in range(50)]
                    if kind == "multiple_choice"
                    else []
                )
                questions.append(
                    {
                        "id": qid,
                        "type": kind,
                        "label": "界" * 500,
                        "description": "界" * 2000,
                        "required": True,
                        "options": options,
                    }
                )
                answers[qid] = [o["id"] for o in options] if options else "界" * 10000
            body = QuestionnaireBody.model_validate(
                {
                    "title": "界" * 200,
                    "description": "界" * 2000,
                    "questions": questions,
                }
            )
            revision = SurveyRevision.objects.create(
                survey=self.survey, body=body.model_dump(mode="json")
            )
            response = SurveyResponse.objects.create(
                survey=self.survey, revision=revision, answers=answers
            )
            did = queue_response_export(
                response_id=response.pk, connection_id=self.connection.pk
            )
            row = SurveyExport.objects.get(delivery_id=did)
            request = SafeHttpRequest(
                url="https://receiver.example/surveys",
                method="POST",
                body=row.payload,
                body_encoding="canonical",
                request_body_limit=8388608,
            )
            _, encoded, _ = _render(request, request.url)
            self.assertLess(len(encoded), 8388608)
            self.assertGreater(len(encoded), 32768)
