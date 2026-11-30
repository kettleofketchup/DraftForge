import json
from dataclasses import replace
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from config.promotion_sync import PromotionAdaptorConfig
from org.api_connections.config import apply_config_patch
from org.api_connections.consent import consent_is_valid, consent_state, revoke_consents
from org.api_connections.lifecycle import (
    disable_orphaned_outbound,
    handle_credential_owner_loss,
    issue_connection_key,
    revoke_connection_keys,
)
from org.api_tokens.tokens import issue_token, revoke_token
from org.features import FeatureKey, set_org_feature
from org.models import (
    Organization,
    OrgApiConnection,
    OrgApiConsentChallenge,
    OrgApiConsentOriginBudget,
    OrgApiDestinationConsent,
    OrgApiOriginSuppression,
    OrgApiPromotionAdoption,
    OrgApiSyncRun,
    OrgLog,
)
from org.models_api_consent import new_connection_public_ref
from org.tests.test_api_connections_crypto import OLD_KEY


class ConsentModelTests(TestCase):
    def setUp(self) -> None:
        self.org: Organization = Organization.objects.create(name="Consent model")
        self.connection: OrgApiConnection = OrgApiConnection.objects.create(
            organization=self.org, name="Adapter"
        )

    def test_public_refs_are_unique_and_generation_starts_at_one(self) -> None:
        other = OrgApiConnection.objects.create(organization=self.org, name="Other")
        for ref in (
            new_connection_public_ref(),
            self.connection.public_ref,
            other.public_ref,
        ):
            self.assertRegex(ref, r"^dfconn_[0-9a-f]{16}$")
        self.assertNotEqual(self.connection.public_ref, other.public_ref)
        self.assertEqual(self.connection.outbound_generation, 1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            OrgApiConnection.objects.create(
                organization=self.org,
                name="Duplicate",
                public_ref=self.connection.public_ref,
            )

    def test_one_open_challenge_per_connection(self) -> None:
        challenge = OrgApiConsentChallenge.objects.create(
            connection=self.connection,
            organization=self.org,
            origin="https://example.com",
        )
        self.assertEqual(challenge.state, "queued")
        self.assertEqual(challenge.nonce_hash, "")
        self.assertIsNone(challenge.sent_at)
        self.assertIsNone(challenge.expires_at)
        for state in ("queued", "sending", "delivered"):
            with self.subTest(state=state):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    OrgApiConsentChallenge.objects.create(
                        connection=self.connection,
                        organization=self.org,
                        origin=challenge.origin,
                        state=state,
                    )
        challenge.state = "expired"
        challenge.save(update_fields=["state"])
        OrgApiConsentChallenge.objects.create(
            connection=self.connection, organization=self.org, origin=challenge.origin
        )

    def test_one_unrevoked_consent_per_capability(self) -> None:
        for capability in ("mmr_pull", "mmr_push", "promotion_push"):
            row = OrgApiDestinationConsent.objects.create(
                connection=self.connection,
                capability=capability,
                origin="https://example.com",
                token_prefix="prefix",
                expires_at=timezone.now() + timedelta(days=30),
            )
            with self.assertRaises(IntegrityError), transaction.atomic():
                OrgApiDestinationConsent.objects.create(
                    connection=self.connection,
                    capability=capability,
                    origin=row.origin,
                    token_prefix="prefix",
                    expires_at=row.expires_at,
                )
            row.revoked_at = timezone.now()
            row.save(update_fields=["revoked_at"])
            OrgApiDestinationConsent.objects.create(
                connection=self.connection,
                capability=capability,
                origin=row.origin,
                token_prefix="prefix",
                expires_at=row.expires_at,
            )

    def test_provenance_requires_destination_prefix_or_attestation_reason(self) -> None:
        for source in ("destination", "operator_attested"):
            with self.subTest(source=source):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    OrgApiDestinationConsent.objects.create(
                        connection=self.connection,
                        capability="promotion_push",
                        source=source,
                        origin="https://example.com",
                        expires_at=timezone.now(),
                    )
        OrgApiDestinationConsent.objects.create(
            connection=self.connection,
            capability="promotion_push",
            source="operator_attested",
            origin="https://example.com",
            attested_reason="Existing operator deployment",
            expires_at=timezone.now() + timedelta(days=30),
        )

    def test_origin_budget_key_is_unique(self) -> None:
        OrgApiConsentOriginBudget.objects.create(
            key="https://example.com", kind="origin"
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            OrgApiConsentOriginBudget.objects.create(
                key="https://example.com", kind="origin"
            )

    def test_suppression_uniqueness_for_global_and_org_scopes(self) -> None:
        other_org = Organization.objects.create(name="Other consent")
        for org in (None, self.org, other_org):
            OrgApiOriginSuppression.objects.create(
                key="https://example.com",
                kind="origin",
                reason="unanswered",
                org=org,
                until=timezone.now() + timedelta(days=7),
            )
            with self.assertRaises(IntegrityError), transaction.atomic():
                OrgApiOriginSuppression.objects.create(
                    key="https://example.com",
                    kind="origin",
                    reason="unanswered",
                    org=org,
                    until=timezone.now() + timedelta(days=7),
                )

    def test_challenge_run_kind_and_audit_actions(self) -> None:
        self.assertEqual(OrgApiSyncRun.Kind.CONSENT_CHALLENGE, "consent_challenge")
        actions = dict(OrgLog._meta.get_field("action").choices)
        for suffix in ("requested", "granted", "revoked", "attested"):
            self.assertIn(f"api_connection_consent_{suffix}", actions)


@override_settings(ORG_API_CREDENTIAL_KEYS=json.dumps([OLD_KEY]))
class ConsentValidityTests(TestCase):
    def setUp(self) -> None:
        self.org: Organization = Organization.objects.create(name="Consent validity")
        self.actor: CustomUser = CustomUser.objects.create_user(username="consenter")
        self.org.admins.add(self.actor)
        set_org_feature(self.org, FeatureKey.MMR_SYNC, enabled=True, actor=None)
        self.token = issue_token(self.org, self.actor, "Adapter").token
        self.connection: OrgApiConnection = self.token.connection
        self.connection.outbound_base_url = "https://example.com/path"
        self.connection.save(update_fields=["outbound_base_url"])
        self.now = timezone.now()

    def proof(self, **kwargs: object) -> OrgApiDestinationConsent:
        values: dict[str, object] = {
            "connection": self.connection,
            "capability": "mmr_push",
            "origin": "https://example.com:443",
            "outbound_auth": self.connection.outbound_auth,
            "outbound_generation": self.connection.outbound_generation,
            "key_version": self.connection.key_version,
            "token": self.token,
            "token_prefix": self.token.prefix,
            "expires_at": self.now + timedelta(days=30),
        }
        values.update(kwargs)
        return OrgApiDestinationConsent.objects.create(**values)

    def test_destination_truth_table(self) -> None:
        cases = [
            ({}, True, None),
            ({"origin": "https://other.example:443"}, False, "origin_changed"),
            ({"outbound_auth": "bearer"}, False, "credential_changed"),
            ({"outbound_generation": 99}, False, "credential_changed"),
            ({"key_version": 99}, False, "key_rotated"),
            ({"token": None}, False, "key_revoked"),
            ({"expires_at": self.now}, False, "expired"),
            (
                {"revoked_at": self.now, "revoked_reason": "withdrawn"},
                False,
                "withdrawn",
            ),
        ]
        for overrides, valid, reason in cases:
            with self.subTest(overrides=overrides):
                self.connection.destination_consents.all().delete()
                row = self.proof(**overrides)
                self.assertEqual(
                    consent_is_valid(self.connection, "mmr_push", self.now), valid
                )
                row.refresh_from_db()
                self.assertEqual(row.revoked_reason or None, reason)
                if not valid:
                    self.assertIsNotNone(row.revoked_at)
                self.assertFalse(
                    consent_is_valid(self.connection, "mmr_pull", self.now)
                )

    def test_token_must_belong_to_connection_and_be_live(self) -> None:
        other = issue_token(self.org, self.actor, "Other").token
        row = self.proof(token=other)
        self.assertFalse(consent_is_valid(self.connection, "mmr_push"))
        row.refresh_from_db()
        self.assertEqual(row.revoked_reason, "key_revoked")
        row.delete()
        row = self.proof()
        revoke_token(self.token, self.actor)
        row.refresh_from_db()
        self.assertEqual(row.revoked_reason, "key_revoked")
        self.assertFalse(consent_is_valid(self.connection, "mmr_push"))

    def test_direct_database_token_revocation_fails_closed(self) -> None:
        self.proof()
        type(self.token).objects.filter(pk=self.token.pk).update(revoked_at=self.now)
        self.assertFalse(consent_is_valid(self.connection, "mmr_push"))
        self.assertEqual(
            consent_state(self.connection).capabilities.mmr_push.reason, "key_revoked"
        )

    def test_operator_origin_blocks_but_automatic_suppression_does_not(self) -> None:
        row = self.proof()
        for reason in ("opted_out", "unanswered"):
            OrgApiOriginSuppression.objects.create(
                key="https://example.com:443",
                kind="origin",
                reason=reason,
            )
        self.assertTrue(consent_is_valid(self.connection, "mmr_push"))
        with override_settings(ORG_API_CONSENT_BLOCKED_ORIGINS=["https://EXAMPLE.com"]):
            self.assertFalse(consent_is_valid(self.connection, "mmr_push"))
        row.refresh_from_db()
        self.assertEqual(row.revoked_reason, "origin_blocked")
        self.assertFalse(consent_is_valid(self.connection, "mmr_push"))

    def test_operator_suppression_expiry_and_scope(self) -> None:
        self.proof()
        suppression = OrgApiOriginSuppression.objects.create(
            key="https://example.com:443",
            kind="origin",
            reason="operator",
            until=self.now,
        )
        self.assertTrue(consent_is_valid(self.connection, "mmr_push", self.now))
        suppression.until = None
        suppression.save()
        self.assertFalse(consent_is_valid(self.connection, "mmr_push", self.now))

    def test_invalid_origin_fails_closed(self) -> None:
        row = self.proof()
        self.connection.outbound_base_url = "not a URL"
        self.connection.save()
        self.assertFalse(consent_is_valid(self.connection, "mmr_push"))
        row.refresh_from_db()
        self.assertEqual(row.revoked_reason, "origin_changed")
        self.assertIsNone(consent_state(self.connection).origin)

    def test_attestation_is_adoption_and_deployment_bound_not_key_bound(self) -> None:
        row = self.proof(
            capability="promotion_push",
            source="operator_attested",
            token=None,
            token_prefix="",
            attested_reason="Operator verified destination",
        )
        adoption = OrgApiPromotionAdoption.objects.create(
            organization=self.org, connection=self.connection
        )
        deployment = PromotionAdaptorConfig(
            enabled=True, base_url="https://example.com"
        )
        with override_settings(PROMOTION_ADAPTOR=deployment):
            self.assertTrue(consent_is_valid(self.connection, "promotion_push"))
            issue_connection_key(self.connection, actor=self.actor, rotate=True)
            self.connection.refresh_from_db()
            self.assertTrue(consent_is_valid(self.connection, "promotion_push"))
            adoption.delete()
            self.assertFalse(consent_is_valid(self.connection, "promotion_push"))
            row.refresh_from_db()
            self.assertEqual(row.revoked_reason, "adoption_changed")
            OrgApiPromotionAdoption.objects.create(
                organization=self.org, connection=self.connection
            )
            self.assertFalse(consent_is_valid(self.connection, "promotion_push"))
        row.delete()
        for url in ("https://other.example", ""):
            with (
                self.subTest(url=url),
                override_settings(PROMOTION_ADAPTOR=replace(deployment, base_url=url)),
            ):
                row = self.proof(
                    capability="promotion_push",
                    source="operator_attested",
                    token=None,
                    token_prefix="",
                    attested_reason="Verified",
                )
                self.assertFalse(consent_is_valid(self.connection, "promotion_push"))
                row.refresh_from_db()
                self.assertEqual(row.revoked_reason, "deployment_origin_changed")
                row.delete()

    def test_attestation_cannot_authorize_mmr(self) -> None:
        self.proof(
            source="operator_attested",
            token=None,
            token_prefix="",
            attested_reason="Verified",
        )
        self.assertFalse(consent_is_valid(self.connection, "mmr_push"))

    def patch(self, **patch: object) -> None:
        self.connection = apply_config_patch(
            self.connection,
            actor=self.actor,
            patch=patch,
            expected_version=self.connection.config_version,
        )

    def test_origin_roundtrip_does_not_resurrect_consent(self) -> None:
        row = self.proof()
        self.patch(outbound_base_url="https://other.example")
        row.refresh_from_db()
        self.assertEqual(row.revoked_reason, "origin_changed")
        self.patch(outbound_base_url="https://example.com/elsewhere")
        self.assertEqual(self.connection.outbound_generation, 3)
        self.assertFalse(consent_is_valid(self.connection, "mmr_push"))

    def test_credential_roundtrip_and_clear_bump_generation(self) -> None:
        self.patch(outbound_auth="bearer", outbound_credential="credential-a")
        row = self.proof()
        for credential in ("credential-b", "credential-a"):
            self.patch(outbound_credential=credential)
        self.assertEqual(self.connection.outbound_generation, 4)
        row.refresh_from_db()
        self.assertEqual(row.revoked_reason, "credential_changed")
        self.assertFalse(consent_is_valid(self.connection, "mmr_push"))
        self.patch(clear_outbound_credential=True)
        self.assertEqual(self.connection.outbound_generation, 5)

    def test_unrelated_and_same_origin_edits_preserve_generation(self) -> None:
        self.proof()
        for patch in (
            {"outbound_base_url": "https://EXAMPLE.com:443/other"},
            {"interval_minutes": 60},
            {"name": "Renamed"},
            {"mmr_push_config": {"path": "/ratings/{org_id}/{game_type}"}},
        ):
            self.patch(**patch)
            self.assertEqual(self.connection.outbound_generation, 1)
            self.assertTrue(consent_is_valid(self.connection, "mmr_push"))

    def test_owner_loss_and_orphan_cleanup_invalidate_generation(self) -> None:
        for orphan in (False, True):
            with self.subTest(orphan=orphan):
                self.connection.destination_consents.all().delete()
                self.connection.outbound_authorizer = None if orphan else self.actor
                self.connection.mmr_push_enabled = True
                self.connection.save()
                before = self.connection.outbound_generation
                row = self.proof()
                if orphan:
                    disable_orphaned_outbound(self.connection.pk)
                else:
                    handle_credential_owner_loss(self.actor)
                self.connection.refresh_from_db()
                row.refresh_from_db()
                self.assertEqual(self.connection.outbound_generation, before + 1)
                self.assertEqual(row.revoked_reason, "credential_changed")

    def test_archive_bumps_generation_and_revokes_consent(self) -> None:
        row = self.proof()
        client = APIClient()
        client.force_authenticate(self.actor)
        url = f"/api/organizations/{self.org.pk}/api-connections/{self.connection.pk}/"
        self.assertEqual(client.delete(url).status_code, 200)
        self.connection.refresh_from_db()
        row.refresh_from_db()
        self.assertEqual(self.connection.outbound_generation, 2)
        self.assertEqual(row.revoked_reason, "credential_changed")

    def test_stale_connection_snapshot_cannot_authorize_changed_destination(
        self,
    ) -> None:
        row = self.proof()
        OrgApiConnection.objects.filter(pk=self.connection.pk).update(
            outbound_base_url="https://other.example"
        )
        self.assertFalse(consent_is_valid(self.connection, "mmr_push"))
        self.assertEqual(
            consent_state(self.connection).origin, "https://other.example:443"
        )
        row.refresh_from_db()
        self.assertEqual(row.revoked_reason, "origin_changed")

    def test_rotation_revokes_destination_without_changing_outbound_generation(
        self,
    ) -> None:
        row = self.proof()
        issue_connection_key(self.connection, actor=self.actor, rotate=True)
        self.connection.refresh_from_db()
        row.refresh_from_db()
        self.assertEqual(row.revoked_reason, "key_rotated")
        self.assertEqual(self.connection.outbound_generation, 1)

    def test_expired_challenge_is_not_pending_before_cleanup(self) -> None:
        OrgApiConsentChallenge.objects.create(
            connection=self.connection,
            organization=self.org,
            origin="https://example.com:443",
            capabilities=["mmr_push"],
            state="delivered",
            expires_at=self.now,
        )
        self.assertEqual(
            consent_state(self.connection, now=self.now).capabilities.mmr_push.state,
            "none",
        )

    def test_queued_challenge_projection_has_bounded_polling_and_cooldown(self) -> None:
        OrgApiConsentChallenge.objects.create(
            connection=self.connection,
            organization=self.org,
            origin="https://example.com:443",
            capabilities=["mmr_push"],
            created_at=self.now,
        )
        state = consent_state(self.connection, now=self.now)
        self.assertEqual(state.capabilities.mmr_push.state, "pending")
        self.assertEqual(state.challenge.expires_at, self.now + timedelta(minutes=15))
        later = consent_state(self.connection, now=self.now + timedelta(minutes=15))
        self.assertEqual(later.capabilities.mmr_push.state, "none")

    def test_auth_mode_change_without_credential_revokes(self) -> None:
        row = self.proof()
        self.patch(clear_outbound_credential=True)
        self.assertEqual(self.connection.outbound_generation, 1)
        self.patch(outbound_auth="bearer")
        row.refresh_from_db()
        self.assertEqual(self.connection.outbound_generation, 2)
        self.assertEqual(row.revoked_reason, "credential_changed")

    def test_key_revocation_preserves_attestation_but_revokes_destination(self) -> None:
        destination = self.proof()
        attested = self.proof(
            capability="promotion_push",
            source="operator_attested",
            token=None,
            token_prefix="",
            attested_reason="Verified",
        )
        revoke_connection_keys(self.connection, actor=self.actor)
        destination.refresh_from_db()
        attested.refresh_from_db()
        self.assertEqual(destination.revoked_reason, "key_revoked")
        self.assertIsNone(attested.revoked_at)

    def test_state_has_all_capabilities_pending_metadata_and_no_secrets(self) -> None:
        self.proof()
        OrgApiConsentChallenge.objects.create(
            connection=self.connection,
            organization=self.org,
            origin="https://example.com:443",
            capabilities=["mmr_pull"],
            nonce_hash="secret-hash",
            expires_at=self.now + timedelta(minutes=15),
        )
        state = consent_state(self.connection, now=self.now)
        self.assertEqual(state.capabilities.mmr_push.state, "granted")
        self.assertEqual(state.capabilities.mmr_push.source, "destination")
        self.assertEqual(state.capabilities.mmr_pull.state, "pending")
        self.assertEqual(state.capabilities.promotion_push.state, "none")
        self.assertEqual(
            state.callback_path,
            f"/api/organizations/{self.org.pk}/integration/v1/consent/",
        )
        self.assertEqual(state.challenge_path, "/.well-known/draftforge/consent")
        wire = state.model_dump_json()
        for secret in ("secret-hash", self.token.secret_hash, self.token.prefix):
            self.assertNotIn(secret, wire)
        self.assertIsNotNone(state.challenge)
        revoke_consents(self.connection, reason="withdrawn")
        self.assertEqual(
            consent_state(self.connection).capabilities.mmr_push.reason, "withdrawn"
        )
