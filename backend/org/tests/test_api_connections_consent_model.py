from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from org.models import (
    Organization,
    OrgApiConnection,
    OrgApiConsentChallenge,
    OrgApiConsentOriginBudget,
    OrgApiDestinationConsent,
    OrgApiOriginSuppression,
    OrgApiSyncRun,
    OrgLog,
)
from org.models_api_consent import new_connection_public_ref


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
