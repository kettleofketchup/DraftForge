import os
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIRequestFactory

from surveys.models import SurveyTemplate
from surveys.test_views import reset_survey


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class SurveyTestEndpointTests(TestCase):
    def test_reset_uses_only_allowlisted_scenarios(self) -> None:
        factory = APIRequestFactory()
        response = reset_survey(
            factory.post("/", {"scenario": "responses"}, format="json")
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("attendee", response.data["invitations"])
        count = SurveyTemplate.objects.count()
        response = reset_survey(
            factory.post("/", {"scenario": "unknown"}, format="json")
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(SurveyTemplate.objects.count(), count)

    def test_production_and_release_are_denied_before_writes(self) -> None:
        for settings in (
            {"TEST": False},
            {"RELEASE": True},
            {"DEBUG": False},
            {"NODE_ENV": "prod"},
        ):
            with self.subTest(settings=settings), override_settings(**settings):
                response = reset_survey(
                    APIRequestFactory().post(
                        "/", {"scenario": "responses"}, format="json"
                    )
                )
                self.assertEqual(response.status_code, 404)
                self.assertFalse(SurveyTemplate.objects.exists())

    def test_finalization_and_invalid_actions_are_scoped(self) -> None:
        factory = APIRequestFactory()
        first = reset_survey(factory.post("/", {"scenario": "waiting"}, format="json"))
        self.assertEqual(first.data["state"], "waiting")
        for payload in (
            {"scenario": "waiting", "action": "unknown"},
            {"scenario": "waiting", "action": []},
            {"scenario": "responses", "action": "finalize"},
            {"scenario": "waiting", "action": "prepare-resume"},
            {"scenario": []},
        ):
            with self.subTest(payload=payload):
                response = reset_survey(factory.post("/", payload, format="json"))
                self.assertEqual(response.status_code, 400)
        final = reset_survey(
            factory.post(
                "/", {"scenario": "waiting", "action": "finalize"}, format="json"
            )
        )
        self.assertEqual(final.status_code, 200)
        self.assertEqual(final.data["survey_id"], first.data["survey_id"])
        self.assertEqual(final.data["state"], "open")
        again = reset_survey(
            factory.post(
                "/", {"scenario": "waiting", "action": "finalize"}, format="json"
            )
        )
        self.assertEqual(again.data["invitations"], final.data["invitations"])

    @patch.dict(os.environ, {"CI": ""})
    def test_external_request_is_denied(self) -> None:
        response = reset_survey(
            APIRequestFactory().post(
                "/", {"scenario": "responses"}, format="json", REMOTE_ADDR="203.0.113.1"
            )
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(SurveyTemplate.objects.exists())
