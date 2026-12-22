from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier
from threading import Event as ThreadEvent
from unittest.mock import patch
from uuid import UUID

from django.db import close_old_connections, connection
from django.test import TransactionTestCase
from django.utils import timezone

from common.safe_http.types import SafeHttpRawResponse
from org.api_connections.push import acquire_delivery_lease
from org.api_connections.runs import outbound_busy
from org.models import OrgApiMmrDelivery, OrgUser
from surveys.delivery import export
from surveys.delivery.queue import queue_response_export
from surveys.models import SurveyExport, SurveyResponse
from surveys.tests.export_fixtures import ExportData


class ExportConcurrencyTests(ExportData, TransactionTestCase):
    now: datetime
    ids: list[UUID]

    def setUp(self) -> None:
        super().setUp()
        self.assertEqual(connection.vendor, "sqlite")
        self.assertFalse(connection.is_in_memory_db())
        self.now = timezone.now()
        self.connection.enabled = self.connection.survey_push_enabled = True
        self.connection.outbound_authorizer = self.user
        self.connection.survey_push_config = {
            "path": "/api/organizations/{org_id}/surveys/",
            "remote_organization_id": "42",
        }
        self.connection.save()
        self.ids = []
        for _ in range(3):
            response = SurveyResponse.objects.create(
                survey=self.survey,
                revision=self.revision,
                answers=self.response.answers,
            )
            self.ids.append(
                queue_response_export(
                    response_id=response.pk, connection_id=self.connection.pk
                )
            )
        with patch.object(export, "survey_export_available", return_value=True):
            for did in self.ids:
                export.resume_export(
                    delivery_id=did,
                    actor=self.user,
                    expected_config_version=1,
                    now=self.now,
                )

    def worker(
        self, did: UUID, barrier: Barrier, *, deliver: bool = False, mmr: bool = False
    ) -> object:
        close_old_connections()
        try:
            connection.ensure_connection()
            connection.transaction_mode = "DEFERRED"
            barrier.wait(timeout=10)
            if mmr:
                return acquire_delivery_lease(did, now=self.now)
            if deliver:
                return export.deliver_export(delivery_id=did, now=self.now)
            return export.claim_export(delivery_id=did, now=self.now)
        finally:
            connection.close()

    @patch.object(export, "survey_export_available", return_value=True)
    def test_independent_sqlite_claims_never_exceed_shared_cap(
        self, gate: object
    ) -> None:
        barrier = Barrier(3)
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda did: self.worker(did, barrier), self.ids))
        self.assertEqual(sum(result is not None for result in results), 2)
        self.assertEqual(outbound_busy(self.org.pk, self.now), 2)
        self.assertEqual(SurveyExport.objects.filter(state="in_flight").count(), 2)

    @patch.object(export, "survey_export_available", return_value=True)
    def test_mmr_and_survey_claims_share_sqlite_serialization(
        self, gate: object
    ) -> None:
        member = OrgUser.objects.create(organization=self.org, user=self.user)
        mmr = OrgApiMmrDelivery.objects.create(
            connection=self.connection,
            org_user=member,
            game_type=1,
            revision=1,
            due_at=self.now,
        )
        barrier = Barrier(3)
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(self.worker, did, barrier) for did in self.ids[:2]]
            futures.append(pool.submit(self.worker, mmr.delivery_id, barrier, mmr=True))
            results = [future.result(timeout=15) for future in futures]
        self.assertEqual(sum(result is not None for result in results), 2)
        self.assertEqual(outbound_busy(self.org.pk, self.now), 2)

    @patch.object(export, "survey_export_available", return_value=True)
    def test_duplicate_workers_make_one_transport_attempt(self, gate: object) -> None:
        did = self.ids[0]
        barrier = Barrier(2)
        entered = ThreadEvent()
        release = ThreadEvent()

        def remote(request: object, **kwargs: object) -> SafeHttpRawResponse:
            entered.set()
            if not release.wait(timeout=10):
                raise AssertionError("transport release timed out")
            return SafeHttpRawResponse(status=503, body=b"")

        with (
            patch.object(export, "request_bytes", side_effect=remote) as transport,
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            first = pool.submit(self.worker, did, barrier, deliver=True)
            second = pool.submit(self.worker, did, barrier, deliver=True)
            self.assertTrue(entered.wait(timeout=10))
            release.set()
            results = [first.result(timeout=15), second.result(timeout=15)]
        self.assertEqual(transport.call_count, 1)
        self.assertEqual(SurveyExport.objects.get(delivery_id=did).attempts, 1)
        self.assertTrue(any(result.state == "retry" for result in results))
