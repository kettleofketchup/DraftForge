import json
from datetime import timedelta
from unittest.mock import patch
from uuid import UUID, uuid4

from cacheops import no_invalidation
from django.db import connection as db_connection
from django.test import TestCase, override_settings
from django.utils import timezone
from structlog.testing import capture_logs

from app.models import CustomUser
from common.safe_http.client import SafeHttpError
from org.api_connections.authority import ConnectionAuthorityLost
from org.api_connections.config import apply_config_patch
from org.api_connections.crypto import seal_credential
from org.api_connections.dm_push import acquire_dm_delivery_lease, step_dm_delivery
from org.api_connections.push import acquire_delivery_lease
from org.api_connections.runs import outbound_busy
from org.models import (
    OrgApiConnection,
    OrgApiDmDelivery,
    OrgApiMmrDelivery,
    OrgFeature,
    OrgUser,
)
from org.tests import test_api_connections_dm_delivery as dm_fixtures
from org.tests.test_api_connections_crypto import OLD_KEY
from org.tests.test_api_connections_push import FakeRemote, echo_ack


@override_settings(ORG_API_CREDENTIAL_KEYS=json.dumps([OLD_KEY]))
class DmPushTests(TestCase):
    setUp = dm_fixtures.DmDeliveryTests.setUp
    record = dm_fixtures.DmDeliveryTests.record

    def delivery(self, key: str = "projection") -> OrgApiDmDelivery:
        outcome = self.record(key=key)
        return OrgApiDmDelivery.objects.get(outcome_id=outcome.pk)

    def step(self, delivery: OrgApiDmDelivery, remote: FakeRemote) -> None:
        fence = acquire_dm_delivery_lease(delivery.delivery_id)
        self.assertIsNotNone(fence)
        assert fence is not None
        with patch("org.api_connections.dm_push.request_json", side_effect=remote):
            step_dm_delivery(delivery.delivery_id, fence=fence)
        delivery.refresh_from_db()

    def test_ack_and_retry_keep_event_identity(self) -> None:
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            outbound_auth="bearer",
            outbound_credential_owner=self.admin,
            outbound_credential_ciphertext=seal_credential(
                "private-secret",
                org_id=self.org.pk,
                connection_id=self.connection.pk,
                origin="https://adapter.example.test",
            ),
            dm_delivery_config={
                "path": "/org/{org_id}/dm",
                "query": {"org": "{{org.id}}"},
            },
        )
        delivery = self.delivery()
        original = delivery.payload
        remote = FakeRemote([(503, {}), (200, echo_ack("unchanged"))])
        before = timezone.now()
        with capture_logs() as logs:
            self.step(delivery, remote)
            self.assertEqual(delivery.state, "retry")
            self.assertGreaterEqual(delivery.due_at, before + timedelta(seconds=15))
            self.assertLess(delivery.due_at, timezone.now() + timedelta(seconds=31))
            OrgApiDmDelivery.objects.filter(pk=delivery.pk).update(due_at=before)
            self.step(delivery, remote)
        self.assertEqual(delivery.state, "applied")
        self.assertEqual(delivery.last_reason, "unchanged")
        self.assertEqual(delivery.attempts, 2)
        self.assertIsNone(delivery.lease_token)
        for request in remote.requests:
            self.assertEqual(request.body, original)
            self.assertEqual(request.idempotency_key, str(delivery.delivery_id))
            self.assertEqual(request.credential, "private-secret")
            self.assertEqual(request.method, "POST")
            self.assertEqual(
                request.url, f"https://adapter.example.test/org/{self.org.pk}/dm"
            )
            self.assertEqual(request.query, {"org": self.org.pk})
        self.assertNotIn(
            "private-secret", str(logs) + str(delivery.payload) + delivery.last_reason
        )

    def test_pause_classification(self) -> None:
        cases = [
            ((200, echo_ack()), "applied", "applied"),
            ((204, None), "paused", "invalid_acknowledgement"),
            (
                (200, {"delivery_id": str(uuid4()), "status": "applied"}),
                "paused",
                "invalid_acknowledgement",
            ),
            ((200, echo_ack("rejected")), "paused", "invalid_acknowledgement"),
            ((401, {}), "paused", "auth_failed"),
            ((403, {}), "paused", "auth_failed"),
            ((400, {}), "paused", "schema_rejected"),
            ((302, {}), "paused", "schema_rejected"),
            ((408, {}), "retry", "http_408"),
            ((429, {}), "retry", "http_429"),
            ((500, {}), "retry", "http_500"),
            (SafeHttpError("invalid_json"), "paused", "invalid_acknowledgement"),
            (SafeHttpError("network_failed"), "retry", "network_failed"),
            (SafeHttpError("dns_failed"), "retry", "dns_failed"),
            (SafeHttpError("deadline_exceeded"), "retry", "deadline_exceeded"),
            (SafeHttpError("blocked_address"), "paused", "blocked_address"),
        ]
        for index, (response, state, reason) in enumerate(cases):
            with self.subTest(response=response):
                delivery = self.delivery(str(index))
                self.step(delivery, FakeRemote([response]))
                self.assertEqual(
                    (delivery.state, delivery.last_reason), (state, reason)
                )
        delivery = self.delivery("exhausted")
        OrgApiDmDelivery.objects.filter(pk=delivery.pk).update(attempts=4)
        self.step(delivery, FakeRemote([(503, {})]))
        self.assertEqual(
            (delivery.state, delivery.last_reason), ("paused", "attempts_exhausted")
        )
        self.assertIsNone(acquire_dm_delivery_lease(delivery.delivery_id))

    def test_send_rechecks_scope_authority_and_config(self) -> None:
        cases = [
            ({"archived_at": timezone.now()}, "canceled", "connection_archived"),
            ({"enabled": False}, "paused", "direction_disabled"),
            ({"dm_delivery_enabled": False}, "paused", "direction_disabled"),
            ({"config_version": 2}, "paused", "configuration_changed"),
            (
                {"outbound_base_url": "https://other.example.test"},
                "paused",
                "origin_changed",
            ),
        ]
        for index, (changes, state, reason) in enumerate(cases):
            with self.subTest(changes=changes):
                delivery = self.delivery(str(index))
                OrgApiConnection.objects.filter(pk=self.connection.pk).update(**changes)
                remote = FakeRemote([])
                self.step(delivery, remote)
                self.assertEqual(
                    (delivery.state, delivery.last_reason), (state, reason)
                )
                self.assertEqual(remote.requests, [])
                self.connection.save()
        delivery = self.delivery("relink")
        CustomUser.objects.filter(pk=self.user.pk).update(discordId="67890")
        remote = FakeRemote([(200, echo_ack())])
        self.step(delivery, remote)
        self.assertEqual(remote.requests[0].body["recipient"]["discord_id"], "12345")
        self.assertEqual(delivery.state, "applied")
        CustomUser.objects.filter(pk=self.user.pk).update(discordId="12345")
        delivery = self.delivery("removed")
        self.assertTrue(OrgUser.objects.filter(pk=self.member.pk).exists())
        with no_invalidation:
            OrgUser.objects.filter(pk=self.member.pk).update(organization=self.other)
        self.step(delivery, FakeRemote([]))
        self.assertEqual(
            (delivery.state, delivery.last_reason), ("canceled", "membership_removed")
        )

    def test_authority_cleanup_outside_sender_atomic(self) -> None:
        delivery = self.delivery()
        lost = ConnectionAuthorityLost(
            principal_id=self.admin.pk,
            organization_id=self.org.pk,
            connection_id=self.connection.pk,
        )
        atomic_depth = len(db_connection.atomic_blocks)
        depths: list[int] = []
        with (
            patch(
                "org.api_connections.dm_push.assert_connection_authority",
                side_effect=lost,
            ),
            patch.object(
                lost,
                "cleanup",
                side_effect=lambda: depths.append(len(db_connection.atomic_blocks)),
            ),
        ):
            self.step(delivery, FakeRemote([]))
        self.assertEqual(
            (delivery.state, delivery.last_reason), ("paused", "authority_lost")
        )
        self.assertEqual(depths, [atomic_depth])

    def test_fence_and_post_network_recheck(self) -> None:
        for index, (changes, state, reason) in enumerate(
            [
                ({"config_version": 2}, "paused", "configuration_changed"),
                (
                    {"outbound_base_url": "https://other.example.test"},
                    "paused",
                    "origin_changed",
                ),
                ({"enabled": False}, "paused", "direction_disabled"),
                ({"archived_at": timezone.now()}, "canceled", "connection_archived"),
                ({"outbound_authorizer_id": None}, "paused", "authority_lost"),
            ]
        ):
            with self.subTest(changes=changes):
                delivery = self.delivery(str(index))

                def change(request: object) -> dict[str, str]:
                    OrgApiConnection.objects.filter(pk=self.connection.pk).update(
                        **changes
                    )
                    return {
                        "delivery_id": str(delivery.delivery_id),
                        "status": "applied",
                    }

                self.step(delivery, FakeRemote([(200, change)]))
                self.assertEqual(
                    (delivery.state, delivery.last_reason), (state, reason)
                )
                self.connection.save()
        delivery = self.delivery("stale")
        new_fence = uuid4()

        def rotate(request: object) -> dict[str, str]:
            OrgApiDmDelivery.objects.filter(pk=delivery.pk).update(
                lease_token=new_fence
            )
            return {"delivery_id": str(delivery.delivery_id), "status": "applied"}

        self.step(delivery, FakeRemote([(200, rotate)]))
        self.assertEqual(
            (delivery.state, delivery.lease_token), ("in_flight", new_fence)
        )
        result = step_dm_delivery(delivery.delivery_id, fence=uuid4())
        self.assertEqual(result.error_code, "stale_fence")

    def test_membership_and_entitlement_loss_during_network(self) -> None:
        for index, loss in enumerate(("membership", "feature")):
            with self.subTest(loss=loss):
                delivery = self.delivery(str(index))
                members = OrgUser.objects.filter(
                    pk=self.member.pk, organization_id=self.org.pk
                )
                list(members)

                def change(request: object) -> dict[str, str]:
                    if loss == "membership":
                        with no_invalidation:
                            OrgUser.objects.filter(pk=self.member.pk).update(
                                organization=self.other
                            )
                    else:
                        OrgFeature.objects.filter(
                            organization=self.org, feature="dm_delivery"
                        ).update(enabled=False)
                    return {
                        "delivery_id": str(delivery.delivery_id),
                        "status": "applied",
                    }

                self.step(delivery, FakeRemote([(200, change)]))
                self.assertEqual(
                    delivery.state, "canceled" if loss == "membership" else "paused"
                )
                self.assertEqual(
                    delivery.last_reason,
                    "membership_removed" if loss == "membership" else "feature_locked",
                )
                OrgUser.objects.filter(pk=self.member.pk).update(organization=self.org)

    def test_api_key_query_keeps_frozen_body_and_uses_current_secret(self) -> None:
        delivery = self.delivery()
        for auth in ("api_key_field", "api_key_header"):
            with self.subTest(auth=auth):
                OrgApiConnection.objects.filter(pk=self.connection.pk).update(
                    outbound_auth=auth,
                    outbound_credential_owner=self.admin,
                    outbound_credential_ciphertext=seal_credential(
                        "replacement-secret",
                        org_id=self.org.pk,
                        connection_id=self.connection.pk,
                        origin="https://adapter.example.test",
                    ),
                    dm_delivery_config={
                        "query": {"key": "{{credential}}"},
                        "credential_field": {"location": "query", "key": "key"},
                    }
                    if auth == "api_key_field"
                    else {},
                )
                OrgApiDmDelivery.objects.filter(pk=delivery.pk).update(state="pending")
                remote = FakeRemote([(200, echo_ack())])
                self.step(delivery, remote)
                self.assertEqual(delivery.state, "applied")
                request = remote.requests[0]
                self.assertEqual(request.credential, "replacement-secret")
                self.assertEqual(request.body, delivery.payload)
                self.assertNotIn(
                    "replacement-secret", str(request.body) + str(request.query)
                )
                self.assertEqual(request.auth, auth)
                if auth == "api_key_field":
                    self.assertEqual(request.credential_field.location, "query")
                    self.assertEqual(request.credential_field.key, "key")
                    self.assertNotIn("key", request.query)

    def test_not_due_missing_and_deleted_member_are_not_sent(self) -> None:
        delivery = self.delivery()
        OrgApiDmDelivery.objects.filter(pk=delivery.pk).update(
            due_at=timezone.now() + timedelta(hours=1)
        )
        self.assertIsNone(acquire_dm_delivery_lease(delivery.delivery_id))
        delivery.refresh_from_db()
        self.assertEqual(delivery.attempts, 0)
        missing = uuid4()
        self.assertIsNone(acquire_dm_delivery_lease(missing))
        self.assertEqual(
            step_dm_delivery(missing, fence=uuid4()).error_code, "not_found"
        )
        OrgApiDmDelivery.objects.filter(pk=delivery.pk).update(
            due_at=timezone.now(), org_user=None
        )
        self.assertIsNone(acquire_dm_delivery_lease(delivery.delivery_id))
        delivery.refresh_from_db()
        self.assertEqual(
            (delivery.state, delivery.last_reason), ("canceled", "membership_removed")
        )

    def test_patch_keeps_queued_history(self) -> None:
        delivery = self.delivery()
        apply_config_patch(
            self.connection,
            patch={"name": "Renamed"},
            actor=self.admin,
            expected_version=1,
        )
        delivery.refresh_from_db()
        self.assertEqual(delivery.state, "pending")
        self.step(delivery, FakeRemote([]))
        self.assertEqual(
            (delivery.state, delivery.last_reason), ("paused", "configuration_changed")
        )

    def test_shared_cap_and_abandoned_lease(self) -> None:
        deliveries = [self.delivery(str(i)) for i in range(3)]
        fences = [acquire_dm_delivery_lease(row.delivery_id) for row in deliveries]
        self.assertTrue(all(fences[:2]))
        self.assertIsNone(fences[2])
        self.assertEqual(outbound_busy(self.org.pk, timezone.now()), 2)
        self.assertEqual(
            outbound_busy(
                self.org.pk, timezone.now(), exclude_dm_delivery=deliveries[0].pk
            ),
            1,
        )
        mmr = OrgApiMmrDelivery.objects.create(
            connection=self.connection,
            org_user=self.member,
            game_type=1,
            revision=1,
            payload={},
            config_version=1,
            destination_origin="https://adapter.example.test:443",
        )
        self.assertIsNone(acquire_delivery_lease(mmr.delivery_id))
        OrgApiDmDelivery.objects.filter(pk=deliveries[0].pk).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )
        fence = acquire_dm_delivery_lease(deliveries[0].delivery_id)
        self.assertIsInstance(fence, UUID)
        self.assertNotEqual(fence, fences[0])
        deliveries[0].refresh_from_db()
        self.assertEqual(deliveries[0].attempts, 2)
        self.assertGreater(
            deliveries[0].lease_expires_at, timezone.now() + timedelta(seconds=59)
        )
        self.assertEqual(
            step_dm_delivery(deliveries[0].delivery_id, fence=fences[0]).error_code,
            "stale_fence",
        )
        OrgApiDmDelivery.objects.filter(pk=deliveries[0].pk).update(
            attempts=5, lease_expires_at=timezone.now()
        )
        self.assertIsNone(acquire_dm_delivery_lease(deliveries[0].delivery_id))
        deliveries[0].refresh_from_db()
        self.assertEqual(
            (deliveries[0].state, deliveries[0].last_reason),
            ("paused", "attempts_exhausted"),
        )
        self.assertIsNotNone(acquire_delivery_lease(mmr.delivery_id))
        self.assertIsNone(acquire_dm_delivery_lease(deliveries[2].delivery_id))
