import hashlib
from datetime import timedelta

from django.test import override_settings
from django.utils import timezone
from rest_framework.response import Response

from org.api_connections.consent_types import ConsentState
from org.api_tokens.tokens import issue_token
from org.features import FeatureKey, set_org_feature
from org.models import OrgApiConsentChallenge, OrgApiLimits, OrgApiTokenUsage
from org.tests.test_api_tokens import ApiTokenBase

NONCE = "dfc_" + "n" * 43


class ConsentViewTests(ApiTokenBase):
    def setUp(self) -> None:
        super().setUp()
        issued = issue_token(self.org, self.admin, "Destination")
        self.token = issued.token
        self.connection = self.token.connection
        self.connection.outbound_base_url = "https://adapter.example.com"
        self.connection.save(update_fields=["outbound_base_url"])
        self.token.operations = []
        self.token.save(update_fields=["operations"])
        self.machine = self.bearer(issued.raw)
        self.url = f"/api/organizations/{self.org.pk}/integration/v1/consent/"
        now = timezone.now()
        self.challenge = OrgApiConsentChallenge.objects.create(
            connection=self.connection,
            organization=self.org,
            origin="https://adapter.example.com:443",
            registrable_domain="example.com",
            capabilities=["mmr_push"],
            outbound_auth=self.connection.outbound_auth,
            outbound_generation=self.connection.outbound_generation,
            key_version=self.connection.key_version,
            nonce_hash=hashlib.sha256(NONCE.encode()).hexdigest(),
            state="sending",
            sent_at=now,
            expires_at=now + timedelta(minutes=15),
        )
        self.body = {
            "type": "draftforge.consent",
            "version": 1,
            "challenge": NONCE,
            "connection_ref": self.connection.public_ref,
            "capabilities": ["mmr_push"],
        }

    def assert_error(self, response: Response, status: int, code: str) -> None:
        self.assertEqual(response.status_code, status, response.data)
        error = response.json()["error"]
        self.assertEqual(set(error), {"code", "message", "request_id"})
        self.assertEqual(error["code"], code)
        self.assertEqual(error["request_id"], response["X-Request-ID"])
        self.assertNotIn(NONCE, str(response.data))

    def test_get_and_hello_without_inbound_grants(self) -> None:
        response = self.machine.get(self.url)
        self.assertEqual(response.status_code, 200)
        state = ConsentState.model_validate(response.json())
        self.assertEqual(state.capabilities.mmr_push.state, "pending")
        with self.captureOnCommitCallbacks(execute=False):
            response = self.machine.post(self.url, self.body, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        state = ConsentState.model_validate(response.json())
        self.assertEqual(state.capabilities.mmr_push.state, "granted")
        self.assertEqual(
            OrgApiTokenUsage.objects.get(token=self.token).request_count, 2
        )
        self.assertNotIn(NONCE, str(response.data))
        self.assertNotIn(self.token.prefix, str(response.data))

    def test_auth_and_org_scoping(self) -> None:
        self.assert_error(self.client.get(self.url), 401, "unauthorized")
        self.assert_error(
            self.machine.get(
                self.url.replace(str(self.org.pk), str(self.other_org.pk), 1)
            ),
            404,
            "not_found",
        )
        self.client.force_authenticate(self.admin)
        self.assert_error(self.client.get(self.url), 401, "unauthorized")

    def test_legacy_and_shared_keys_refused(self) -> None:
        for field, obj in (
            ("legacy_credential", self.token),
            ("legacy_multi_credential", self.connection),
        ):
            setattr(obj, field, True)
            obj.save(update_fields=[field])
            self.assert_error(
                self.machine.get(self.url), 403, "consent_requires_connection_key"
            )
            setattr(obj, field, False)
            obj.save(update_fields=[field])

    def test_current_admin_and_active_owner_required(self) -> None:
        self.org.admins.remove(self.admin)
        self.assert_error(self.machine.get(self.url), 403, "not_permitted")
        self.admin.is_active = False
        self.admin.save(update_fields=["is_active"])
        self.assert_error(self.machine.get(self.url), 401, "unauthorized")

    def test_budget_and_strict_json(self) -> None:
        for body in ('{"version":1,"version":1}', "[]", '{"value":NaN}'):
            self.assert_error(
                self.machine.post(self.url, body, content_type="application/json"),
                400,
                "invalid_request",
            )
        self.assert_error(
            self.machine.post(self.url, self.body | {"extra": NONCE}, format="json"),
            400,
            "invalid_payload",
        )
        self.assertEqual(
            OrgApiTokenUsage.objects.get(token=self.token).request_count, 4
        )
        OrgApiLimits.objects.create(organization=self.org, per_minute=1, per_day=5000)
        self.assert_error(self.machine.get(self.url), 429, "rate_limited")

    def test_wrong_nonce_burns_proof_after_five_attempts(self) -> None:
        body = self.body | {"challenge": "dfc_" + "x" * 43}
        for _ in range(4):
            self.assert_error(
                self.machine.post(self.url, body, format="json"),
                400,
                "consent_challenge_invalid",
            )
        self.assert_error(
            self.machine.post(self.url, body, format="json"),
            400,
            "consent_challenge_exhausted",
        )
        self.challenge.refresh_from_db()
        self.assertEqual(self.challenge.failed_attempts, 5)
        self.assertEqual(self.challenge.state, "exhausted")

    def test_expired_nonce_has_same_refusal_as_wrong_nonce(self) -> None:
        self.challenge.expires_at = timezone.now()
        self.challenge.save(update_fields=["expires_at"])
        self.assert_error(
            self.machine.post(self.url, self.body, format="json"),
            400,
            "consent_challenge_invalid",
        )

    def test_changed_origin_refuses_proof(self) -> None:
        self.connection.outbound_base_url = "https://other.example.com"
        self.connection.save(update_fields=["outbound_base_url"])
        self.assert_error(
            self.machine.post(self.url, self.body, format="json"),
            409,
            "consent_challenge_stale",
        )

    def test_unrequested_capability_refused(self) -> None:
        self.assert_error(
            self.machine.post(
                self.url, self.body | {"capabilities": ["mmr_pull"]}, format="json"
            ),
            400,
            "capability_not_requested",
        )

    def test_feature_entitlement_required_for_hello_not_get(self) -> None:
        set_org_feature(self.org, FeatureKey.MMR_SYNC, enabled=False, actor=None)
        self.assertEqual(self.machine.get(self.url).status_code, 200)
        self.assert_error(
            self.machine.post(self.url, self.body, format="json"),
            403,
            "feature_not_enabled",
        )

    @override_settings(
        ORG_API_CONSENT_BLOCKED_ORIGINS=["https://adapter.example.com:443"]
    )
    def test_operator_block_refuses_proof(self) -> None:
        self.assert_error(
            self.machine.post(self.url, self.body, format="json"),
            409,
            "consent_origin_blocked",
        )

    def test_disabled_connection_and_revoked_key_refused(self) -> None:
        self.connection.inbound_enabled = False
        self.connection.save(update_fields=["inbound_enabled"])
        self.assert_error(self.machine.get(self.url), 401, "unauthorized")
        self.connection.inbound_enabled = True
        self.connection.save(update_fields=["inbound_enabled"])
        self.token.revoked_at = timezone.now()
        self.token.save(update_fields=["revoked_at"])
        self.assert_error(self.machine.get(self.url), 401, "unauthorized")

    def test_withdraw_and_replay(self) -> None:
        self.machine.post(self.url, self.body, format="json")
        self.assert_error(
            self.machine.post(self.url, self.body, format="json"),
            400,
            "consent_challenge_invalid",
        )
        response = self.machine.post(
            self.url,
            {
                "type": "draftforge.consent_withdraw",
                "version": 1,
                "capabilities": ["mmr_push"],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        state = ConsentState.model_validate(response.json())
        self.assertEqual(state.capabilities.mmr_push.reason, "withdrawn")
