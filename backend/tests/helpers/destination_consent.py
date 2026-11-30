"""Test-only helper that records genuinely bound destination consent rows."""

import secrets
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from app.models import CustomUser
from common.safe_http.origin import canonical_origin
from org.api_tokens.tokens import hash_secret
from org.models import OrgApiConnection, OrgApiDestinationConsent, OrgApiToken


class ConsentFixtureUnavailable(RuntimeError):
    pass


def consent_connection(
    connection: OrgApiConnection,
    actor: CustomUser,
    capabilities: list[str],
) -> list[OrgApiDestinationConsent]:
    """Bind consent to the connection's current origin, credential and live key."""
    if (
        not settings.TEST
        or settings.RELEASE
        or settings.NODE_ENV in ("prod", "release")
    ):
        raise ConsentFixtureUnavailable("consent fixture is test-only")
    current = OrgApiConnection.objects.get(pk=connection.pk)
    token = current.tokens.filter(revoked_at__isnull=True).order_by(
        "pk"
    ).first() or OrgApiToken.objects.create(
        connection=current,
        organization_id=current.organization_id,
        user=actor,
        issued_by=actor,
        name="Consent fixture",
        prefix=secrets.token_hex(6),
        secret_hash=hash_secret(secrets.token_urlsafe(16)),
        operations=list(current.operations),
    )
    now = timezone.now()
    rows: list[OrgApiDestinationConsent] = []
    for capability in capabilities:
        OrgApiDestinationConsent.objects.filter(
            connection=current, capability=capability, revoked_at__isnull=True
        ).update(revoked_at=now, revoked_reason="withdrawn")
        rows.append(
            OrgApiDestinationConsent.objects.create(
                connection=current,
                capability=capability,
                origin=canonical_origin(current.outbound_base_url),
                outbound_auth=current.outbound_auth,
                outbound_generation=current.outbound_generation,
                key_version=current.key_version,
                token=token,
                token_prefix=token.prefix,
                expires_at=now + timedelta(days=30),
            )
        )
    return rows
