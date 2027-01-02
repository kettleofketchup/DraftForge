from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from seasons.models import SeasonNotice
from seasons.notices.plan import LEASE
from seasons.notices.schemas import PlanOut, SweepOut
from seasons.tests.test_notice_plan import NoticeCase

BASE = "/api/internal/seasons/notices"


@override_settings(INTERNAL_SERVICE_TOKEN="season-internal-test")
class NoticeInternalApiTests(NoticeCase):
    def setUp(self) -> None:
        self.api = APIClient()
        self.api.credentials(HTTP_X_INTERNAL_TOKEN="season-internal-test")

    def test_every_endpoint_needs_the_token(self) -> None:
        notice = self.decision()
        for path in (
            "sweep",
            f"{notice.pk}/plan",
            f"{notice.pk}/channel-start",
            f"{notice.pk}/finish",
        ):
            with self.subTest(path=path):
                response = APIClient().post(f"{BASE}/{path}/", {}, format="json")
                self.assertIn(response.status_code, (401, 403))
                self.assertEqual(response["Cache-Control"], "no-store, private")
        notice.refresh_from_db()
        self.assertEqual((notice.attempts, notice.enqueued_at), (0, None))

    def test_sweep_plan_and_finish(self) -> None:
        notice = self.decision()
        response = self.api.post(f"{BASE}/sweep/", {}, format="json")
        self.assertEqual(response["Cache-Control"], "no-store, private")
        swept = SweepOut.model_validate(response.json())
        self.assertEqual(swept.notice_ids, [notice.pk])

        response = self.api.post(f"{BASE}/{notice.pk}/plan/", {}, format="json")
        self.assertEqual(response["Cache-Control"], "no-store, private")
        plan = PlanOut.model_validate(response.json())
        self.assertEqual(plan.action, "send")

        result = {"user_id": self.cap_a.pk, "status": "sent", "from_ledger": True}
        body = {"attempt_token": plan.attempt_token, "dm": {"results": [result]}}
        url = f"{BASE}/{notice.pk}/finish/"
        self.assertEqual(self.api.post(url, {}, format="json").status_code, 400)
        stale = self.api.post(url, {**body, "attempt_token": "old"}, format="json")
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale["Cache-Control"], "no-store, private")
        response = self.api.post(url, body, format="json")
        self.assertEqual(response.status_code, 200)
        notice.refresh_from_db()
        self.assertEqual(notice.status, "done")
        self.assertLessEqual(notice.finished_at, timezone.now())

    def test_channel_start(self) -> None:
        notice = self.decision(channel_state="pending")
        SeasonNotice.objects.filter(pk=notice.pk).update(
            attempt_token="tok", lease_until=timezone.now() + LEASE
        )
        url = f"{BASE}/{notice.pk}/channel-start/"
        for body, status in (
            ({}, 400),
            ({"attempt_token": ""}, 400),
            ({"attempt_token": "old"}, 409),
            ({"attempt_token": "tok"}, 200),
            ({"attempt_token": "tok"}, 409),
        ):
            with self.subTest(body=body, status=status):
                response = self.api.post(url, body, format="json")
                self.assertEqual(response.status_code, status)
                self.assertEqual(response["Cache-Control"], "no-store, private")
        notice.refresh_from_db()
        self.assertEqual(notice.channel_state, "sending")

    def test_missing_notice_is_404(self) -> None:
        token = {"attempt_token": "x"}
        for path, body in (("plan", {}), ("channel-start", token), ("finish", token)):
            response = self.api.post(f"{BASE}/999999/{path}/", body, format="json")
            self.assertEqual(response.status_code, 404)
