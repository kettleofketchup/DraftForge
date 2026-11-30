import json
from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from org.api_connections.crypto import seal_credential
from org.api_connections.dm_push import acquire_dm_delivery_lease, step_dm_delivery
from org.models import OrgApiConnection, OrgApiDmDelivery, OrgFeature, OrgLog
from org.tests import test_api_connections_dm_delivery as dm_fixtures
from org.tests.test_api_connections_crypto import OLD_KEY
from org.tests.test_api_connections_push import FakeRemote, echo_ack


@override_settings(ORG_API_CREDENTIAL_KEYS=json.dumps([OLD_KEY]))
class DmRecoveryTests(TestCase):
    _set_up_fixtures = dm_fixtures.DmDeliveryTests.setUp
    record = dm_fixtures.DmDeliveryTests.record

    def setUp(self) -> None:
        self._set_up_fixtures()
        cache.clear()
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.url = (
            f"/api/organizations/{self.org.pk}/api-connections/"
            f"{self.connection.pk}/dm-deliveries/"
        )

    def delivery(self, key: str = "recovery", **fields: object) -> OrgApiDmDelivery:
        outcome = self.record(key=key)
        row = OrgApiDmDelivery.objects.get(outcome_id=outcome.pk)
        OrgApiDmDelivery.objects.filter(pk=row.pk).update(
            state="paused", last_reason="configuration_changed", **fields
        )
        row.refresh_from_db()
        return row

    def resume(self, **fields: object) -> Response:
        return self.client.post(
            self.url + "resume/", {"config_version": 1, **fields}, format="json"
        )

    def test_dm_list_permissions_and_cursor_binding(self) -> None:
        first = self.delivery()
        OrgApiDmDelivery.objects.bulk_create(
            [
                OrgApiDmDelivery(
                    connection=self.connection,
                    org_user=self.member,
                    dm_id=1000 + index,
                    outcome_id=1000 + index,
                    sequence=5,
                    dm_status="sent",
                    payload=first.payload,
                    state="paused",
                    last_reason="configuration_changed",
                )
                for index in range(50)
            ]
        )
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["counts"]["paused"], 51)
        self.assertEqual(body["paused_reasons"], {"configuration_changed": 51})
        self.assertEqual(len(body["rows"]), 50)
        row = body["rows"][0]
        self.assertEqual(
            set(row),
            {
                "delivery_id",
                "ledger_id",
                "kind",
                "dm_status",
                "org_user_id",
                "display_name",
                "state",
                "attempts",
                "last_reason",
                "created_at",
                "due_at",
            },
        )
        self.assertEqual(row["kind"], "signup_reminder")
        self.assertEqual(row["org_user_id"], self.member.pk)
        self.assertEqual(row["display_name"], "dm-member")
        self.assertNotIn("12345", str(body))
        cursor = body["next_cursor"]
        second = self.client.get(self.url, {"cursor": cursor}).json()
        self.assertEqual(second["counts"]["paused"], 51)
        self.assertEqual(len(second["rows"]), 1)
        self.assertIsNone(second["next_cursor"])
        self.assertFalse(
            {r["delivery_id"] for r in body["rows"]}
            & {r["delivery_id"] for r in second["rows"]}
        )
        other_connection = OrgApiConnection.objects.create(
            organization=self.org, name="Other"
        )
        other_url = self.url.replace(
            f"/{self.connection.pk}/dm-", f"/{other_connection.pk}/dm-"
        )
        for url, params in (
            (self.url, {"state": "bogus"}),
            (self.url, {"extra": "x"}),
            (self.url, {"cursor": "broken"}),
            (self.url, {"cursor": cursor, "state": "paused"}),
            (other_url, {"cursor": cursor}),
        ):
            self.assertEqual(self.client.get(url, params).status_code, 400)
        other_org_url = self.url.replace(
            f"/organizations/{self.org.pk}/", f"/organizations/{self.other.pk}/"
        )
        self.assertEqual(self.client.get(other_org_url).status_code, 404)
        self.assertEqual(
            self.client.post(
                other_org_url + "resume/", {"config_version": 1}, format="json"
            ).status_code,
            404,
        )
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.resume().status_code, 403)
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_resume_preserves_payload_id_and_adopts_version(self) -> None:
        row = self.delivery(
            attempts=5, lease_token=uuid4(), lease_expires_at=timezone.now()
        )
        original = deepcopy(row.payload)
        original_id = row.delivery_id
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(config_version=2)
        response = self.resume()
        self.assertEqual(response.status_code, 409)
        response = self.resume(config_version=2)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.json(), {"resumed": 1})
        row.refresh_from_db()
        self.assertEqual((row.state, row.attempts, row.config_version), ("retry", 0, 2))
        self.assertIsNone(row.lease_token)
        self.assertIsNone(row.lease_expires_at)
        self.assertEqual(row.payload, original)
        self.assertEqual(row.delivery_id, original_id)
        audit = OrgLog.objects.get(action="resume_dm_deliveries")
        self.assertEqual(
            audit.details,
            {
                "connection_id": self.connection.pk,
                "fields": [],
                "credential_changed": False,
            },
        )
        remote = FakeRemote([(200, echo_ack())])
        fence = acquire_dm_delivery_lease(row.delivery_id)
        assert fence is not None
        with patch("org.api_connections.dm_push.request_json", side_effect=remote):
            step_dm_delivery(row.delivery_id, fence=fence)
        row.refresh_from_db()
        self.assertEqual(row.state, "applied")
        self.assertEqual(remote.requests[0].body, original)
        self.assertEqual(remote.requests[0].idempotency_key, str(original_id))

    def test_auth_failure_requires_credential_replacement(self) -> None:
        row = self.delivery()
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            outbound_auth="bearer",
            outbound_credential_owner=self.admin,
            outbound_credential_ciphertext=seal_credential(
                "private-secret",
                org_id=self.org.pk,
                connection_id=self.connection.pk,
                origin="https://adapter.example.test",
            ),
            outbound_credential_set_at=timezone.now() - timedelta(hours=1),
        )
        OrgApiDmDelivery.objects.filter(pk=row.pk).update(state="retry")
        fence = acquire_dm_delivery_lease(row.delivery_id)
        assert fence is not None
        with patch(
            "org.api_connections.dm_push.request_json",
            side_effect=FakeRemote([(401, {})]),
        ):
            step_dm_delivery(row.delivery_id, fence=fence)
        self.assertEqual(self.resume().json(), {"resumed": 0})
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(config_version=2)
        self.assertEqual(self.resume(config_version=2).json(), {"resumed": 0})
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            outbound_credential_set_at=timezone.now()
        )
        self.assertEqual(self.resume(config_version=2).json(), {"resumed": 1})
        row.refresh_from_db()
        self.assertEqual(row.config_version, 2)
        remote = FakeRemote([(200, echo_ack())])
        fence = acquire_dm_delivery_lease(row.delivery_id)
        assert fence is not None
        with patch("org.api_connections.dm_push.request_json", side_effect=remote):
            step_dm_delivery(row.delivery_id, fence=fence)
        row.refresh_from_db()
        self.assertEqual(row.state, "applied")
        self.assertEqual(remote.requests[0].idempotency_key, str(row.delivery_id))

    def test_none_auth_requires_newer_config(self) -> None:
        row = self.delivery()
        OrgApiDmDelivery.objects.filter(pk=row.pk).update(last_reason="auth_failed")
        self.assertEqual(self.resume().json(), {"resumed": 0})
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(config_version=2)
        self.assertEqual(self.resume(config_version=2).json(), {"resumed": 1})

    def test_origin_rebind_is_explicit_and_audited(self) -> None:
        row = self.delivery()
        original = deepcopy(row.payload)
        OrgApiDmDelivery.objects.filter(pk=row.pk).update(last_reason="origin_changed")
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            outbound_base_url="https://new.example.test",
            config_version=2,
        )
        self.assertEqual(self.resume(config_version=2).json(), {"resumed": 0})
        row.refresh_from_db()
        self.assertEqual(row.destination_origin, "https://adapter.example.test:443")
        self.assertEqual(
            self.resume(config_version=2, rebind_origin=True).json(), {"resumed": 1}
        )
        row.refresh_from_db()
        self.assertEqual(row.destination_origin, "https://new.example.test:443")
        self.assertEqual(row.payload, original)
        self.assertEqual(row.config_version, 2)
        audit = OrgLog.objects.filter(action="rebind_dm_deliveries").get()
        self.assertEqual(audit.actor_id, self.admin.pk)
        self.assertEqual(
            audit.details,
            {
                "connection_id": self.connection.pk,
                "fields": ["destination_origin"],
                "credential_changed": False,
            },
        )
        self.assertNotIn("12345", str(audit.details))

    def test_resume_rechecks_member_selection_and_limit(self) -> None:
        row = self.delivery()
        OrgApiDmDelivery.objects.filter(pk=row.pk).update(org_user=None)
        self.assertEqual(self.resume().json(), {"resumed": 0})
        row.refresh_from_db()
        self.assertEqual(
            (row.state, row.last_reason), ("canceled", "membership_removed")
        )
        deselected = self.delivery("deselected")
        unsent = self.delivery("unsent", dm_status="failed")
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            dm_delivery_config={"kinds": ["lobby_info"]}
        )
        self.assertEqual(self.resume().json(), {"resumed": 0})
        deselected.refresh_from_db()
        self.assertEqual(
            (deselected.state, deselected.last_reason),
            ("canceled", "no_longer_selected"),
        )
        OrgApiDmDelivery.objects.filter(pk=unsent.pk).update(state="paused")
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            dm_delivery_config={}
        )
        self.assertEqual(self.resume().json(), {"resumed": 0})
        unsent.refresh_from_db()
        self.assertEqual(
            (unsent.state, unsent.last_reason), ("canceled", "no_longer_selected")
        )
        OrgApiDmDelivery.objects.bulk_create(
            [
                OrgApiDmDelivery(
                    connection=self.connection,
                    org_user=self.member,
                    dm_id=1000 + index,
                    outcome_id=1000 + index,
                    sequence=5,
                    dm_status="sent",
                    payload=row.payload,
                    destination_origin=row.destination_origin,
                    state="paused",
                    last_reason="attempts_exhausted",
                )
                for index in range(501)
            ]
        )
        self.assertEqual(self.resume().json(), {"resumed": 500})
        self.assertEqual(OrgApiDmDelivery.objects.filter(state="paused").count(), 1)

    def test_resume_validation_authority_and_budget(self) -> None:
        row = self.delivery()
        for body in (
            {},
            {"config_version": True},
            {"config_version": "1"},
            {"config_version": 1, "rebind_origin": "true"},
            {"config_version": 1, "unknown": True},
            [],
        ):
            self.assertEqual(
                self.client.post(self.url + "resume/", body, format="json").status_code,
                400,
            )
        OrgFeature.objects.filter(organization=self.org, feature="dm_delivery").update(
            enabled=False
        )
        self.assertEqual(self.resume().status_code, 403)
        OrgFeature.objects.filter(organization=self.org, feature="dm_delivery").update(
            enabled=True
        )
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            dm_delivery_enabled=False
        )
        self.assertEqual(self.resume().status_code, 403)
        row.refresh_from_db()
        self.assertEqual(row.state, "paused")
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            dm_delivery_enabled=True
        )
        cache.clear()
        for _ in range(5):
            self.assertEqual(self.resume().status_code, 200)
        self.assertEqual(self.resume().status_code, 429)

    def test_rebind_does_not_bypass_auth_recovery(self) -> None:
        row = self.delivery()
        OrgApiDmDelivery.objects.filter(pk=row.pk).update(last_reason="auth_failed")
        self.assertEqual(self.resume(rebind_origin=True).json(), {"resumed": 0})
        row.refresh_from_db()
        self.assertEqual((row.state, row.last_reason), ("paused", "auth_failed"))

    def test_list_counts_ignore_filter_and_keeps_deleted_member_nullable(self) -> None:
        row = self.delivery()
        applied = self.delivery("applied")
        OrgApiDmDelivery.objects.filter(pk=applied.pk).update(state="applied")
        OrgApiDmDelivery.objects.filter(pk=row.pk).update(org_user=None)
        response = self.client.get(self.url, {"state": "paused"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual((data["counts"]["paused"], data["counts"]["applied"]), (1, 1))
        self.assertEqual(len(data["rows"]), 1)
        self.assertIsNone(data["rows"][0]["org_user_id"])
        self.assertIsNone(data["rows"][0]["display_name"])

    def test_resume_uses_uncached_membership_scope(self) -> None:
        row = self.delivery()
        OrgApiDmDelivery.objects.filter(pk=row.pk).update(org_user=self.member)
        self.member.organization_id = self.other.pk
        self.member.save(update_fields=["organization"])
        self.assertEqual(self.resume().json(), {"resumed": 0})
        row.refresh_from_db()
        self.assertEqual(
            (row.state, row.last_reason), ("canceled", "membership_removed")
        )

    def test_resume_requires_current_authorizing_principal(self) -> None:
        row = self.delivery()
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            outbound_authorizer=None
        )
        self.assertEqual(self.resume().status_code, 403)
        self.connection.refresh_from_db()
        row.refresh_from_db()
        self.assertFalse(self.connection.dm_delivery_enabled)
        self.assertEqual(row.state, "paused")

    def test_resume_requires_session_csrf(self) -> None:
        row = self.delivery()
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(self.admin)
        response = client.post(
            self.url + "resume/", {"config_version": 1}, format="json"
        )
        self.assertEqual(response.status_code, 403)
        row.refresh_from_db()
        self.assertEqual(row.state, "paused")
