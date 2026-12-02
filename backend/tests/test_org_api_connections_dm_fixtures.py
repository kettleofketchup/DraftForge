import json
import time
from copy import deepcopy
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone
from pydantic import ValidationError
from rest_framework.test import APIClient

from common.safe_http.origin import canonical_origin
from common.safe_http.types import SafeHttpRequest
from discordbot.models import DiscordDM, DiscordDMOutcome
from org.api_connections import dm_push
from org.models import OrgApiConnection, OrgApiDmDelivery
from tests.data.org_api_connections import (
    AC_ADMIN,
    API_CONNECTIONS_ORG,
    FAKE_GOOD_CREDENTIAL,
    FAKE_ORIGIN,
)
from tests.helpers.org_api_connections_transport import (
    FakeTransportUnavailable,
    drive_connection_work,
    fake_calls,
    install_fake_transport,
    uninstall_fake_transport,
)
from tests.populate.org_api_connections import reset_org_api_connections_data


@override_settings(TEST=True, DEBUG=True, ROOT_URLCONF="tests.urls")
class DmFixtureTests(TestCase):
    def setUp(self) -> None:
        install_fake_transport()
        self.addCleanup(uninstall_fake_transport)
        reset_org_api_connections_data()
        self.client: APIClient = APIClient()
        self.connection: OrgApiConnection = OrgApiConnection.objects.create(
            organization_id=API_CONNECTIONS_ORG.pk,
            name="DM fixture adapter",
            enabled=True,
            dm_delivery_enabled=True,
            dm_delivery_enabled_at=timezone.now(),
            dm_delivery_config={"path": "/dm-events/{org_id}"},
            outbound_base_url=FAKE_ORIGIN,
            outbound_authorizer_id=AC_ADMIN.pk,
        )

    def emit(self, recipient: str) -> int:
        response = self.client.post(
            "/org-api-connections/dm-outcomes/",
            {"recipient": recipient},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.data["ledger_id"]

    def test_real_ledger_projects_only_member_and_delivers_scrubbed_capture(
        self,
    ) -> None:
        member = self.emit("member")
        outsider = self.emit("non_member")
        self.assertNotEqual(member, self.emit("member"))
        self.assertEqual(DiscordDM.objects.get(pk=member).status, "sent")
        self.assertTrue(DiscordDMOutcome.objects.filter(dm_id=outsider).exists())
        self.assertFalse(OrgApiDmDelivery.objects.filter(dm_id=outsider).exists())
        self.assertEqual(OrgApiDmDelivery.objects.count(), 2)
        drive_connection_work([API_CONNECTIONS_ORG.pk], max_steps=1)
        self.assertEqual(len(fake_calls()), 1)
        call = fake_calls()[0]
        self.assertEqual(
            set(call), {"method", "host", "path", "status", "body", "idempotency_key"}
        )
        self.assertEqual(call["body"]["dm"]["ledger_id"], member)
        self.assertEqual(call["body"]["delivery_id"], call["idempotency_key"])
        self.assertEqual(call["host"], "ratings.connections.test")
        self.assertEqual(call["path"], f"/dm-events/{API_CONNECTIONS_ORG.pk}")
        self.assertEqual(OrgApiDmDelivery.objects.get(dm_id=member).state, "applied")
        state = self.client.get("/org-api-connections/state/")
        self.assertEqual(state.status_code, 200)
        self.assertEqual(
            [row["state"] for row in state.data["dm_deliveries"]],
            ["applied", "pending"],
        )
        self.assertEqual(state.data["calls"], fake_calls())
        reset_org_api_connections_data()
        self.assertFalse(OrgApiDmDelivery.objects.exists())
        self.assertFalse(
            DiscordDMOutcome.objects.filter(reconciled_at__isnull=True).exists()
        )
        self.assertTrue(DiscordDM.objects.filter(pk=member).exists())

    def test_capture_excludes_credentials_and_rejects_unscoped_payloads(self) -> None:
        self.emit("member")
        delivery = OrgApiDmDelivery.objects.get()
        request = SafeHttpRequest(
            url=f"{FAKE_ORIGIN}/dm-events/{API_CONNECTIONS_ORG.pk}",
            method="POST",
            body=delivery.payload,
            auth="bearer",
            credential=FAKE_GOOD_CREDENTIAL,
            credential_origin=canonical_origin(FAKE_ORIGIN),
            idempotency_key=str(delivery.delivery_id),
        )
        response = dm_push.request_json(request, deadline=time.monotonic() + 5)
        self.assertEqual(response.status, 200)
        self.assertNotIn(FAKE_GOOD_CREDENTIAL, json.dumps(fake_calls()))
        self.assertNotIn("Authorization", json.dumps(fake_calls()))
        invalid = deepcopy(delivery.payload)
        invalid["organization_id"] = 1
        with self.assertRaises(FakeTransportUnavailable):
            dm_push.request_json(
                request.model_copy(update={"body": invalid}),
                deadline=time.monotonic() + 5,
            )
        invalid = deepcopy(delivery.payload)
        invalid["message"] = "must not be captured"
        with self.assertRaises(ValidationError):
            dm_push.request_json(
                request.model_copy(update={"body": invalid}),
                deadline=time.monotonic() + 5,
            )
        self.assertEqual(len(fake_calls()), 1)

    def test_fixture_drive_is_bounded_and_drains_multiple_deliveries(self) -> None:
        for _ in range(4):
            self.emit("member")
        result = drive_connection_work([API_CONNECTIONS_ORG.pk], max_steps=2)
        self.assertEqual(result["steps"], 2)
        self.assertEqual(OrgApiDmDelivery.objects.filter(state="applied").count(), 2)
        drive_connection_work([API_CONNECTIONS_ORG.pk])
        self.assertEqual(OrgApiDmDelivery.objects.filter(state="applied").count(), 4)
        self.assertEqual(len(fake_calls()), 4)

    def test_fixed_scope_and_production_guard(self) -> None:
        for body in (
            {"recipient": "other"},
            {"recipient": "member", "organization_id": 1},
        ):
            response = self.client.post(
                "/org-api-connections/dm-outcomes/", body, format="json"
            )
            self.assertEqual(response.status_code, 400)
        with patch(
            "tests.test_org_api_connections.isTestEnvironment", return_value=False
        ):
            response = self.client.post(
                "/org-api-connections/dm-outcomes/",
                {"recipient": "member"},
                format="json",
            )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(DiscordDMOutcome.objects.exists())

    def test_drive_rejects_non_fixture_orgs(self) -> None:
        with self.assertRaises(ValueError):
            drive_connection_work([1])
