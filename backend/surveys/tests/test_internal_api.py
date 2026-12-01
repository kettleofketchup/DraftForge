from django.test import override_settings
from rest_framework.test import APIClient

from surveys.tests.test_submissions import RespondentFixture


@override_settings(INTERNAL_SERVICE_TOKEN="survey-internal-test")
class SurveyInternalAPITests(RespondentFixture):
    def setUp(self) -> None:
        super().setUp()
        self.api = APIClient()
        self.api.credentials(HTTP_X_INTERNAL_TOKEN="survey-internal-test")

    def test_internal_auth_required_for_all_endpoints(self) -> None:
        for endpoint in (
            "reconcile",
            "dm-plan",
            "dm-authorize",
            "dm-finalize",
            "export-dispatch",
        ):
            response = APIClient().post(
                f"/api/internal/surveys/{endpoint}/", {}, format="json"
            )
            self.assertIn(response.status_code, (401, 403))

    def test_strict_limits_and_binding_and_no_worker_status(self) -> None:
        for body in (
            {"limit": 101},
            {"limit": 0},
            {"limit": True},
            {"limit": "1"},
            {"limit": 1, "extra": "no"},
        ):
            response = self.api.post(
                "/api/internal/surveys/dm-plan/", body, format="json"
            )
            self.assertEqual(response.status_code, 400, body)
        response = self.api.post(
            "/api/internal/surveys/dm-plan/", {"limit": 100}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        (plan,) = response.json()["plans"]
        binding = plan["survey_claim"]
        response = self.api.post(
            "/api/internal/surveys/dm-authorize/", binding, format="json"
        )
        self.assertEqual(response.json(), {"authorized": True})
        response = self.api.post(
            "/api/internal/surveys/dm-finalize/",
            {**binding, "status": "sent", "ledger_id": 42},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        response = self.api.post(
            "/api/internal/surveys/dm-finalize/", binding, format="json"
        )
        self.assertEqual(response.json()["state"], "retry")
        self.assertEqual(response["Cache-Control"], "no-store, private")

    def test_export_dispatch_has_separate_strict_batch_budget(self) -> None:
        for limit in (0, 21, True, "1"):
            response = self.api.post(
                "/api/internal/surveys/export-dispatch/",
                {"limit": limit},
                format="json",
            )
            self.assertEqual(response.status_code, 400)
        response = self.api.post(
            "/api/internal/surveys/export-dispatch/", {"limit": 20}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"dispatched": 0})
        self.assertEqual(response["Cache-Control"], "no-store, private")

    def test_reconcile_is_bounded(self) -> None:
        response = self.api.post(
            "/api/internal/surveys/reconcile/", {"limit": 100}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"reconciled": 1})
