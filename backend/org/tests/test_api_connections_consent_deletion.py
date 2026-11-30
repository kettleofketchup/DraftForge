from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from org.api_tokens.tokens import issue_token
from org.models import (
    Organization,
    OrgApiConnection,
    OrgApiConsentChallenge,
    OrgApiDestinationConsent,
    OrgApiToken,
)


class ConsentDeletionTests(TestCase):
    def setUp(self) -> None:
        self.org: Organization = Organization.objects.create(name="Consent deletion")
        self.keeper: CustomUser = CustomUser.objects.create_user(username="keeper")
        self.owner: CustomUser = CustomUser.objects.create_user(username="key-owner")
        self.org.admins.add(self.keeper, self.owner)

    def make_history(self, user: CustomUser) -> tuple[OrgApiConnection, OrgApiToken]:
        issued = issue_token(self.org, user, "Destination key")
        token = issued.token
        connection = token.connection
        challenge = OrgApiConsentChallenge.objects.create(
            connection=connection,
            organization=self.org,
            origin="https://example.com",
            requested_by=user,
            state="consumed",
        )
        expires = timezone.now() + timedelta(days=30)
        OrgApiDestinationConsent.objects.create(
            connection=connection,
            capability="mmr_pull",
            origin="https://example.com",
            token=token,
            token_prefix=token.prefix,
            challenge=challenge,
            expires_at=expires,
        )
        OrgApiDestinationConsent.objects.create(
            connection=connection,
            capability="mmr_push",
            origin="https://example.com",
            token=token,
            token_prefix=token.prefix,
            challenge=challenge,
            expires_at=expires,
            revoked_at=timezone.now(),
            revoked_reason="key_rotated",
        )
        OrgApiDestinationConsent.objects.create(
            connection=connection,
            capability="promotion_push",
            origin="https://example.com",
            source="operator_attested",
            attested_by=user,
            attested_reason="Operator deployment",
            expires_at=expires,
        )
        return connection, token

    def test_user_deletion_keeps_history_and_nulls_token(self) -> None:
        connection, token = self.make_history(self.owner)
        self.owner.delete()
        self.assertFalse(OrgApiToken.objects.filter(pk=token.pk).exists())
        rows = OrgApiDestinationConsent.objects.filter(connection=connection)
        self.assertEqual(rows.count(), 3)
        self.assertFalse(rows.filter(token__isnull=False).exists())
        self.assertEqual(
            set(
                rows.filter(source="destination").values_list("token_prefix", flat=True)
            ),
            {token.prefix},
        )
        self.assertIsNone(rows.get(source="operator_attested").attested_by)
        self.assertIsNone(
            OrgApiConsentChallenge.objects.get(connection=connection).requested_by
        )

    def test_org_deletion_removes_consent_history(self) -> None:
        connection, _token = self.make_history(self.owner)
        self.org.delete()
        self.assertFalse(OrgApiConnection.objects.filter(pk=connection.pk).exists())
        self.assertFalse(OrgApiDestinationConsent.objects.exists())
        self.assertFalse(OrgApiConsentChallenge.objects.exists())
