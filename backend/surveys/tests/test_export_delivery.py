import hashlib
import json
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import UUID, uuid4

from django.utils import timezone

from common.safe_http.client import SafeHttpError, _render
from common.safe_http.types import SafeHttpRawResponse
from org.api_connections.config import apply_config_patch
from org.api_connections.schemas import ConnectionConfigError
from org.api_connections.serializers import ConnectionSerializer
from surveys.delivery import export
from surveys.delivery.queue import queue_response_export
from surveys.delivery.wire import build_response_payload
from surveys.models import SurveyExport, SurveyResponse
from surveys.tests.export_fixtures import ExportSetup


class ExportFixture(ExportSetup):
    now: datetime
    did: UUID

    def setUp(self) -> None:
        super().setUp()
        self.org.owner = self.user
        self.org.save()
        self.connection.enabled = True
        self.connection.outbound_authorizer = self.user
        self.connection.survey_push_enabled = True
        self.connection.survey_push_config = {
            "path": "/api/organizations/{org_id}/surveys/",
            "remote_organization_id": "42",
        }
        self.connection.save()
        self.now = timezone.now()
        self.did = queue_response_export(
            response_id=self.response.pk, connection_id=self.connection.pk
        )

    def activate(self) -> None:
        export.resume_export(
            delivery_id=self.did,
            actor=self.user,
            expected_config_version=self.connection.config_version,
            now=self.now,
        )

    def row(self) -> SurveyExport:
        return SurveyExport.objects.get(delivery_id=self.did)

    def ack(self, *, durable: bool = True) -> SafeHttpRawResponse:
        return SafeHttpRawResponse(
            status=200,
            body=json.dumps(
                {
                    "delivery_id": str(self.did),
                    "status": "applied",
                    "applied": True,
                    "durable": durable,
                }
            ).encode(),
        )


class ExportDeliveryTests(ExportFixture):
    def test_production_gate_blocks_resume_and_activation(self) -> None:
        self.assertFalse(
            ConnectionSerializer(self.connection).data["survey_export_available"]
        )
        with self.assertRaises(ConnectionConfigError) as caught:
            apply_config_patch(
                self.connection,
                actor=self.user,
                patch={"survey_push_enabled": True},
                expected_version=1,
            )
        self.assertEqual(caught.exception.code, "survey_writeback_unavailable")
        with self.assertRaises(export.ExportHold) as caught:
            self.activate()
        self.assertEqual(caught.exception.code, "survey_writeback_unavailable")
        with patch.object(export, "request_bytes") as transport:
            result = export.deliver_export(delivery_id=self.did, now=self.now)
        transport.assert_not_called()
        self.assertEqual(result.state, "held")

    @patch.object(export, "survey_export_available", return_value=True)
    def test_pre_dispatch_unicode_intent_recovers_without_rehashing(
        self, gate: object
    ) -> None:
        response = SurveyResponse.objects.create(
            survey=self.survey,
            revision=self.revision,
            answers={self.revision.body["questions"][0]["id"]: "有用な会議"},
        )
        did = uuid4()
        payload = build_response_payload(response, delivery_id=did).model_dump(
            mode="json"
        )
        legacy_bytes = json.dumps(
            payload, sort_keys=True, separators=(",", ":")
        ).encode()
        original_hash = hashlib.sha256(legacy_bytes).hexdigest()
        row = SurveyExport.objects.create(
            response=response,
            connection=self.connection,
            delivery_id=did,
            payload=payload,
            payload_hash=original_hash,
            destination_organization_id=self.org.pk,
            destination_origin="https://receiver.example:443",
            destination_path="/api/organizations/42/surveys/",
            remote_organization_id="42",
        )
        export.resume_export(
            delivery_id=did, actor=self.user, expected_config_version=1, now=self.now
        )
        ack = SafeHttpRawResponse(
            status=200,
            body=json.dumps(
                {
                    "delivery_id": str(did),
                    "status": "unchanged",
                    "applied": True,
                    "durable": True,
                }
            ).encode(),
        )
        with patch.object(export, "request_bytes", return_value=ack) as transport:
            self.assertEqual(
                export.deliver_export(delivery_id=did, now=self.now).state, "applied"
            )
        request = transport.call_args.args[0]
        self.assertEqual(_render(request, request.url)[1], legacy_bytes)
        row.refresh_from_db()
        self.assertEqual(row.payload_hash, original_hash)
        self.assertEqual(row.payload, payload)

    @patch.object(export, "survey_export_available", return_value=True)
    def test_success_uses_exact_payload_and_does_not_repeat(self, gate: object) -> None:
        self.activate()
        before = self.row()
        self.survey.state = "cancelled"
        self.survey.save()
        with patch.object(
            export, "request_bytes", return_value=self.ack()
        ) as transport:
            result = export.deliver_export(delivery_id=self.did, now=self.now)
            export.deliver_export(delivery_id=self.did, now=self.now)
        self.assertEqual(result.state, "applied")
        self.assertEqual(transport.call_count, 1)
        request = transport.call_args.args[0]
        self.assertEqual(request.idempotency_key, str(self.did))
        self.assertEqual(request.body, before.payload)
        self.assertEqual(
            request.url, "https://receiver.example:443/api/organizations/42/surveys/"
        )
        self.assertEqual(request.request_body_limit, 8388608)

    @patch.object(export, "survey_export_available", return_value=True)
    def test_lost_ack_retries_same_key_bytes_then_stops_at_five(
        self, gate: object
    ) -> None:
        self.activate()
        requests = []

        def outage(request: object, **kwargs: object) -> SafeHttpRawResponse:
            requests.append(request)
            raise SafeHttpError("network_failed")

        now = self.now
        with patch.object(export, "request_bytes", side_effect=outage):
            for attempt in range(5):
                result = export.deliver_export(delivery_id=self.did, now=now)
                row = self.row()
                self.assertEqual(row.attempts, attempt + 1)
                if attempt < 4:
                    self.assertEqual(result.state, "retry")
                    self.assertGreater(row.due_at, now)
                    self.assertLessEqual(row.due_at - now, timedelta(seconds=1800))
                    now = row.due_at
            self.assertEqual(result.state, "paused")
            export.deliver_export(delivery_id=self.did, now=now + timedelta(days=1))
        self.assertEqual(len(requests), 5)
        self.assertEqual(len({r.idempotency_key for r in requests}), 1)
        self.assertTrue(all(r.body == requests[0].body for r in requests))

    @patch.object(export, "survey_export_available", return_value=True)
    def test_timeout_after_remote_commit_replays_same_immutable_envelope(
        self, gate: object
    ) -> None:
        self.activate()
        stored = {}
        calls = []

        def receiver(request: object, **kwargs: object) -> SafeHttpRawResponse:
            encoded = json.dumps(
                request.body, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode()
            calls.append(request.idempotency_key)
            if request.idempotency_key not in stored:
                stored[request.idempotency_key] = encoded
                raise SafeHttpError("deadline_exceeded")
            self.assertEqual(stored[request.idempotency_key], encoded)
            return self.ack()

        with patch.object(export, "request_bytes", side_effect=receiver):
            self.assertEqual(
                export.deliver_export(delivery_id=self.did, now=self.now).state, "retry"
            )
            self.assertEqual(
                export.deliver_export(
                    delivery_id=self.did, now=self.row().due_at
                ).state,
                "applied",
            )
        self.assertEqual(len(stored), 1)
        self.assertEqual(calls, [str(self.did), str(self.did)])

    @patch.object(export, "survey_export_available", return_value=True)
    def test_acknowledgement_must_match_and_be_durable(self, gate: object) -> None:
        for ack in (
            {"delivery_id": str(self.did), "status": "applied"},
            {
                "delivery_id": str(self.did),
                "status": "unchanged",
                "durable": False,
                "applied": True,
            },
            {
                "delivery_id": "other",
                "status": "applied",
                "durable": True,
                "applied": True,
            },
            {
                "delivery_id": str(self.did),
                "status": "applied",
                "durable": 1,
                "applied": 1,
            },
        ):
            self.activate()
            with patch.object(
                export,
                "request_bytes",
                return_value=SafeHttpRawResponse(
                    status=200, body=json.dumps(ack).encode()
                ),
            ):
                self.assertEqual(
                    export.deliver_export(delivery_id=self.did, now=self.now).state,
                    "paused",
                )

    @patch.object(export, "survey_export_available", return_value=True)
    def test_expired_packet_cannot_finalize_under_original_clock(
        self, gate: object
    ) -> None:
        self.activate()
        with (
            patch.object(export, "request_bytes", return_value=self.ack()),
            patch.object(
                export.time, "monotonic", side_effect=[100.0, 100.0, 100.0, 161.0]
            ),
        ):
            result = export.deliver_export(delivery_id=self.did, now=self.now)
        self.assertEqual(result.reason, "stale_fence")
        self.assertEqual(self.row().state, "in_flight")

    @patch.object(export, "survey_export_available", return_value=True)
    def test_batch_advances_clock_before_claiming_later_packets(
        self, gate: object
    ) -> None:
        self.activate()
        response = SurveyResponse.objects.create(
            survey=self.survey, revision=self.revision, answers=self.response.answers
        )
        second = queue_response_export(
            response_id=response.pk, connection_id=self.connection.pk
        )
        export.resume_export(
            delivery_id=second, actor=self.user, expected_config_version=1, now=self.now
        )
        clock = [0.0]
        leases = []

        def remote(request: object, **kwargs: object) -> SafeHttpRawResponse:
            row = SurveyExport.objects.get(delivery_id=request.idempotency_key)
            leases.append(row.lease_until)
            clock[0] += 20
            return SafeHttpRawResponse(status=503, body=b"")

        with (
            patch.object(export.time, "monotonic", side_effect=lambda: clock[0]),
            patch.object(export, "request_bytes", side_effect=remote),
        ):
            self.assertEqual(export.dispatch_exports(now=self.now, limit=20), 2)
        self.assertEqual(
            leases, [self.now + timedelta(seconds=60), self.now + timedelta(seconds=80)]
        )
        due = list(
            SurveyExport.objects.order_by("due_at").values_list("due_at", flat=True)
        )
        self.assertGreaterEqual(due[0], self.now + timedelta(seconds=35))
        self.assertGreaterEqual(due[1], self.now + timedelta(seconds=55))

    @patch.object(export, "survey_export_available", return_value=True)
    def test_http_classification_and_retry_after(self, gate: object) -> None:
        for status, state in (
            (408, "retry"),
            (429, "retry"),
            (503, "retry"),
            (401, "paused"),
            (403, "paused"),
            (409, "paused"),
            (400, "paused"),
            (302, "paused"),
        ):
            self.activate()
            with patch.object(
                export,
                "request_bytes",
                return_value=SafeHttpRawResponse(
                    status=status, body=b"secret remote diagnostics", retry_after="120"
                ),
            ):
                result = export.deliver_export(delivery_id=self.did, now=self.now)
            self.assertEqual(result.state, state)
            self.assertNotIn("secret", self.row().last_reason)
            if state == "retry":
                self.assertGreaterEqual(
                    self.row().due_at, self.now + timedelta(seconds=120)
                )
                self.assertLess(self.row().due_at, self.now + timedelta(seconds=121))
