import json
from datetime import timedelta
from unittest.mock import patch

from django.test import override_settings
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from app.models import CustomUser
from org.api_connections.config import apply_config_patch
from org.models import OrgApiRunCheckpoint, OrgApiSyncRun
from org.models_promotion_sync import OutboxState, PromotionContactOutbox
from org.tests.test_api_connections_crypto import OLD_KEY
from surveys.delivery import export
from surveys.delivery.queue import queue_response_export
from surveys.models import SurveyExport, SurveyResponse
from surveys.tests.test_export_delivery import ExportFixture


@patch.object(export, "survey_export_available", return_value=True)
class ExportAuthorityTests(ExportFixture):
    def test_public_connections_start_off_and_refuse_unavailable_activation(
        self, gate: object
    ) -> None:
        api = APIClient()
        api.force_authenticate(self.user)
        url = f"/api/organizations/{self.org.pk}/api-connections/"
        created = api.post(url, {"name": "Export connection"}, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        self.assertFalse(created.data["survey_push_enabled"])
        self.assertFalse(created.data["survey_export_available"])
        self.assertEqual(
            created.data["survey_push_config"]["path"],
            "/api/v1/organizations/{org_id}/survey-responses",
        )
        denied = api.patch(
            f"{url}{created.data['id']}/",
            {
                "config_version": 1,
                "enabled": True,
                "outbound_base_url": "https://receiver.example",
                "survey_push_enabled": True,
            },
            format="json",
        )
        self.assertEqual(denied.status_code, 400, denied.data)
        self.assertEqual(denied.data["code"], "survey_writeback_unavailable")

    def test_resume_adopts_version_preserving_all_immutable_data(
        self, gate: object
    ) -> None:
        self.activate()
        lease = export.claim_export(delivery_id=self.did, now=self.now)
        before = self.row()
        self.connection.config_version += 1
        self.connection.save()
        with self.assertRaises(export.ExportHold):
            export.resume_export(
                delivery_id=self.did,
                actor=self.user,
                expected_config_version=1,
                now=self.now,
            )
        export.resume_export(
            delivery_id=self.did,
            actor=self.user,
            expected_config_version=2,
            now=self.now,
        )
        after = self.row()
        for field in SurveyExport.immutable_fields:
            self.assertEqual(getattr(before, field), getattr(after, field))
        self.assertEqual(after.config_version, 2)
        self.assertEqual(after.attempts, 0)
        self.assertNotEqual(after.lease_token, lease.token)
        self.assertGreater(after.fence, before.fence)

    def test_destination_drift_holds_and_requires_explicit_resume_after_return(
        self, gate: object
    ) -> None:
        self.activate()
        self.connection.outbound_base_url = "https://changed.example"
        self.connection.config_version = 2
        self.connection.save()
        with patch.object(export, "request_bytes") as transport:
            result = export.deliver_export(delivery_id=self.did, now=self.now)
        transport.assert_not_called()
        self.assertEqual(result.state, "held")
        with self.assertRaises(export.ExportHold):
            export.resume_export(
                delivery_id=self.did,
                actor=self.user,
                expected_config_version=2,
                now=self.now,
            )
        self.connection.outbound_base_url = "https://receiver.example"
        self.connection.config_version = 3
        self.connection.save()
        self.assertIsNone(export.claim_export(delivery_id=self.did, now=self.now))
        export.resume_export(
            delivery_id=self.did,
            actor=self.user,
            expected_config_version=3,
            now=self.now,
        )
        self.assertIsNotNone(export.claim_export(delivery_id=self.did, now=self.now))

    def test_directions_owner_disable_archive_and_path_are_independent(
        self, gate: object
    ) -> None:
        for field, value in (
            ("survey_push_enabled", False),
            ("enabled", False),
            ("archived_at", self.now),
            ("outbound_authorizer", None),
            (
                "survey_push_config",
                {"path": "/elsewhere/{org_id}/", "remote_organization_id": "42"},
            ),
            (
                "survey_push_config",
                {
                    "path": "/api/organizations/{org_id}/surveys/",
                    "remote_organization_id": "43",
                },
            ),
        ):
            self.connection.refresh_from_db()
            old = getattr(self.connection, field)
            setattr(self.connection, field, value)
            self.connection.save()
            with self.subTest(field=field), self.assertRaises(export.ExportHold):
                self.activate()
            setattr(self.connection, field, old)
            self.connection.save()
        outsider = CustomUser.objects.create(username="export-outsider")
        with self.assertRaises(PermissionDenied):
            export.resume_export(
                delivery_id=self.did,
                actor=outsider,
                expected_config_version=1,
                now=self.now,
            )
        self.assertEqual(self.row().state, "held")

    def test_revoked_claim_cannot_start_request_after_same_version_resume(
        self, gate: object
    ) -> None:
        self.activate()
        claim = export.claim_export

        def replaced_claim(**kwargs: object) -> object:
            lease = claim(**kwargs)
            export.resume_export(
                delivery_id=self.did,
                actor=self.user,
                expected_config_version=1,
                now=self.now,
            )
            return lease

        with (
            patch.object(export, "claim_export", side_effect=replaced_claim),
            patch.object(export, "request_bytes", return_value=self.ack()) as transport,
        ):
            result = export.deliver_export(delivery_id=self.did, now=self.now)
        transport.assert_not_called()
        self.assertEqual(result.reason, "stale_fence")
        self.assertEqual(self.row().state, "pending")

    def test_inflight_config_change_and_resume_fences_late_success(
        self, gate: object
    ) -> None:
        self.activate()

        def remote(request: object, **kwargs: object) -> object:
            self.connection.config_version = 2
            self.connection.save()
            export.resume_export(
                delivery_id=self.did,
                actor=self.user,
                expected_config_version=2,
                now=self.now,
            )
            return self.ack()

        with patch.object(export, "request_bytes", side_effect=remote):
            result = export.deliver_export(delivery_id=self.did, now=self.now)
        self.assertEqual(result.reason, "stale_fence")
        self.assertEqual(self.row().state, "pending")
        self.assertEqual(self.row().attempts, 0)

    @override_settings(ORG_API_CREDENTIAL_KEYS=json.dumps([OLD_KEY]))
    def test_credential_replacement_and_disable_reenable_need_explicit_resume(
        self, gate: object
    ) -> None:
        self.activate()
        before = self.row()
        with patch(
            "org.api_connections.config.survey_export_available", return_value=True
        ):
            self.connection = apply_config_patch(
                self.connection,
                actor=self.user,
                patch={
                    "outbound_auth": "bearer",
                    "outbound_credential": "local-test-secret",
                },
                expected_version=1,
            )
            with patch.object(export, "request_bytes") as transport:
                self.assertEqual(
                    export.deliver_export(delivery_id=self.did, now=self.now).state,
                    "held",
                )
            transport.assert_not_called()
            export.resume_export(
                delivery_id=self.did,
                actor=self.user,
                expected_config_version=2,
                now=self.now,
            )
            self.connection = apply_config_patch(
                self.connection,
                actor=self.user,
                patch={"enabled": False},
                expected_version=2,
            )
            with patch.object(export, "request_bytes") as transport:
                self.assertEqual(
                    export.deliver_export(delivery_id=self.did, now=self.now).state,
                    "held",
                )
            transport.assert_not_called()
            self.connection = apply_config_patch(
                self.connection,
                actor=self.user,
                patch={"enabled": True},
                expected_version=3,
            )
        self.assertIsNone(export.claim_export(delivery_id=self.did, now=self.now))
        export.resume_export(
            delivery_id=self.did,
            actor=self.user,
            expected_config_version=4,
            now=self.now,
        )
        with patch.object(
            export, "request_bytes", return_value=self.ack()
        ) as transport:
            self.assertEqual(
                export.deliver_export(delivery_id=self.did, now=self.now).state,
                "applied",
            )
        self.assertEqual(transport.call_args.args[0].credential, "local-test-secret")
        after = self.row()
        for field in SurveyExport.immutable_fields:
            self.assertEqual(getattr(before, field), getattr(after, field))

    def test_lost_owner_authority_uses_shared_connection_cleanup(
        self, gate: object
    ) -> None:
        self.activate()
        CustomUser.objects.filter(pk=self.user.pk).update(is_active=False)
        with patch.object(export, "request_bytes") as transport:
            result = export.deliver_export(delivery_id=self.did, now=self.now)
        transport.assert_not_called()
        self.assertEqual(result.state, "held")
        self.connection.refresh_from_db()
        self.assertFalse(self.connection.survey_push_enabled)
        self.assertIsNone(self.connection.outbound_authorizer_id)

    def test_pull_and_promotion_inflight_requests_hold_survey_capacity(
        self, gate: object
    ) -> None:
        self.activate()
        run = OrgApiSyncRun.objects.create(
            organization=self.org,
            connection=self.connection,
            kind="mmr_pull",
            state="running",
            lease_expires_at=self.now + timedelta(seconds=60),
        )
        OrgApiRunCheckpoint.objects.create(run=run, phase="fetch_inflight")
        promotion = PromotionContactOutbox.objects.create(
            organization=self.org,
            connection=self.connection,
            local_send_id=1,
            event_id=self.event.pk,
            sent_at=self.now,
            state=OutboxState.IN_FLIGHT,
            lease_expires_at=self.now + timedelta(seconds=60),
        )
        self.assertIsNone(export.claim_export(delivery_id=self.did, now=self.now))
        promotion.state = OutboxState.APPLIED
        promotion.save(update_fields=["state"])
        self.assertIsNotNone(export.claim_export(delivery_id=self.did, now=self.now))

    def test_shared_budget_includes_survey_leases(self, gate: object) -> None:
        ids = [self.did]
        for _ in range(2):
            response = SurveyResponse.objects.create(
                survey=self.survey,
                revision=self.revision,
                answers=self.response.answers,
            )
            ids.append(
                queue_response_export(
                    response_id=response.pk, connection_id=self.connection.pk
                )
            )
        for did in ids:
            export.resume_export(
                delivery_id=did,
                actor=self.user,
                expected_config_version=1,
                now=self.now,
            )
        self.assertIsNotNone(export.claim_export(delivery_id=ids[0], now=self.now))
        self.assertIsNotNone(export.claim_export(delivery_id=ids[1], now=self.now))
        self.assertIsNone(export.claim_export(delivery_id=ids[2], now=self.now))
        self.assertIsNotNone(
            export.claim_export(
                delivery_id=ids[2], now=self.now + timedelta(seconds=61)
            )
        )
