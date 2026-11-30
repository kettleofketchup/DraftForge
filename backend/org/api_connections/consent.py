from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from common.safe_http.origin import InvalidOriginError, canonical_origin
from org.api_connections.consent_types import (
    CAPABILITIES,
    Capability,
    CapabilityConsentState,
    ConsentCapabilities,
    ConsentChallengeState,
    ConsentState,
    RevocationReason,
)
from org.models import (
    OrgApiConnection,
    OrgApiConsentChallenge,
    OrgApiDestinationConsent,
    OrgApiOriginSuppression,
    OrgApiPromotionAdoption,
    OrgApiToken,
    OrgLog,
)
from org.models_api_consent import OPEN_CHALLENGE_STATES
from telemetry.logging import get_logger

log = get_logger(__name__)

DESTINATION = OrgApiDestinationConsent.Source.DESTINATION
ATTESTED = OrgApiDestinationConsent.Source.OPERATOR_ATTESTED


def connection_origin(connection: OrgApiConnection) -> str | None:
    if not connection.outbound_base_url:
        return None
    try:
        return canonical_origin(connection.outbound_base_url)
    except InvalidOriginError:
        return None


def _deployment_origin() -> str | None:
    base_url = settings.PROMOTION_ADAPTOR.base_url
    if not base_url:
        return None
    try:
        return canonical_origin(base_url)
    except InvalidOriginError:
        return None


def origin_blocked(
    origin: str, *, organization_id: int, now: datetime | None = None
) -> bool:
    now = now or timezone.now()
    for entry in settings.ORG_API_CONSENT_BLOCKED_ORIGINS:
        try:
            if canonical_origin(entry) == origin:
                return True
        except InvalidOriginError:
            continue
    return OrgApiOriginSuppression.objects.filter(
        Q(until__isnull=True) | Q(until__gt=now),
        Q(org__isnull=True) | Q(org_id=organization_id),
        kind="origin",
        key=origin,
        reason=OrgApiOriginSuppression.Reason.OPERATOR,
    ).exists()


def _revoke(
    connection: OrgApiConnection,
    rows: QuerySet[OrgApiDestinationConsent],
    reason: RevocationReason,
) -> list[str]:
    live = rows.filter(revoked_at__isnull=True)
    capabilities = sorted(live.values_list("capability", flat=True))
    if not capabilities:
        return []
    live.update(revoked_at=timezone.now(), revoked_reason=reason)
    OrgLog.objects.create(
        organization_id=connection.organization_id,
        actor=None,
        action="api_connection_consent_revoked",
        details={
            "connection_id": connection.pk,
            "capabilities": capabilities,
            "reason": reason,
        },
    )
    log.info(
        "api_connection_consent_revoked",
        system="org",
        subsystem="api_connections",
        org_id=connection.organization_id,
        connection_id=connection.pk,
        capabilities=capabilities,
        reason=reason,
    )
    return capabilities


@transaction.atomic
def revoke_consents(
    connection: OrgApiConnection,
    *,
    reason: RevocationReason,
    destination_only: bool = False,
    token: OrgApiToken | None = None,
) -> None:
    current = _fresh(connection)
    if current is None:
        return
    rows = OrgApiDestinationConsent.objects.filter(connection=current)
    if destination_only:
        rows = rows.filter(source=DESTINATION)
    if token is not None:
        rows = rows.filter(token=token)
    _revoke(connection, rows, reason)


def _invalid_reason(
    connection: OrgApiConnection,
    row: OrgApiDestinationConsent,
    now: datetime,
) -> RevocationReason | None:
    if row.expires_at <= now:
        return "expired"
    origin = connection_origin(connection)
    if origin is None or row.origin != origin or connection.archived_at is not None:
        return "origin_changed"
    if (
        row.outbound_auth != connection.outbound_auth
        or row.outbound_generation != connection.outbound_generation
    ):
        return "credential_changed"
    if origin_blocked(origin, organization_id=connection.organization_id, now=now):
        return "origin_blocked"
    if row.source == ATTESTED:
        if (
            row.capability != "promotion_push"
            or not OrgApiPromotionAdoption.objects.filter(
                organization_id=connection.organization_id, connection_id=connection.pk
            ).exists()
        ):
            return "adoption_changed"
        if row.origin != _deployment_origin():
            return "deployment_origin_changed"
        return None
    if row.source != DESTINATION:
        return "key_revoked"
    if row.key_version != connection.key_version:
        return "key_rotated"
    if (
        row.token_id is None
        or not OrgApiToken.objects.filter(
            pk=row.token_id, connection_id=connection.pk, revoked_at__isnull=True
        ).exists()
    ):
        return "key_revoked"
    return None


def _live_row(
    connection: OrgApiConnection, capability: Capability, now: datetime
) -> OrgApiDestinationConsent | None:
    row = OrgApiDestinationConsent.objects.filter(
        connection_id=connection.pk, capability=capability, revoked_at__isnull=True
    ).first()
    if row is None:
        return None
    reason = _invalid_reason(connection, row, now)
    if reason is None:
        return row
    _revoke(connection, OrgApiDestinationConsent.objects.filter(pk=row.pk), reason)
    return None


def _fresh(connection: OrgApiConnection) -> OrgApiConnection | None:
    return OrgApiConnection.objects.select_for_update().filter(pk=connection.pk).first()


@transaction.atomic
def consent_is_valid(
    connection: OrgApiConnection,
    capability: Capability,
    now: datetime | None = None,
) -> bool:
    current = _fresh(connection)
    if current is None:
        return False
    return _live_row(current, capability, now or timezone.now()) is not None


def _capability_state(
    connection: OrgApiConnection,
    capability: Capability,
    now: datetime,
    pending: set[str],
) -> CapabilityConsentState:
    row = _live_row(connection, capability, now)
    if row is not None:
        return CapabilityConsentState(
            state="granted",
            granted_at=row.granted_at,
            expires_at=row.expires_at,
            source=row.source,
        )
    if capability in pending:
        return CapabilityConsentState(state="pending")
    last = (
        OrgApiDestinationConsent.objects.filter(
            connection_id=connection.pk, capability=capability
        )
        .order_by("-revoked_at", "-pk")
        .first()
    )
    if last is None:
        return CapabilityConsentState(state="none")
    return CapabilityConsentState(
        state="expired" if last.revoked_reason == "expired" else "revoked",
        granted_at=last.granted_at,
        expires_at=last.expires_at,
        reason=last.revoked_reason or None,
        source=last.source,
    )


@transaction.atomic
def consent_state(
    connection: OrgApiConnection, *, now: datetime | None = None
) -> ConsentState:
    now = now or timezone.now()
    connection = _fresh(connection) or connection
    challenge = (
        OrgApiConsentChallenge.objects.filter(connection_id=connection.pk)
        .order_by("-created_at")
        .first()
    )
    expires_at = (
        challenge.expires_at or challenge.created_at + timedelta(minutes=15)
        if challenge is not None
        else None
    )
    pending: set[str] = (
        set(challenge.capabilities)
        if challenge is not None
        and challenge.state in OPEN_CHALLENGE_STATES
        and expires_at is not None
        and expires_at > now
        else set()
    )
    capabilities = ConsentCapabilities(
        **{
            capability: _capability_state(connection, capability, now, pending)
            for capability in CAPABILITIES
        }
    )
    return ConsentState(
        connection_ref=connection.public_ref,
        origin=connection_origin(connection),
        capabilities=capabilities,
        challenge=(
            None
            if challenge is None
            else ConsentChallengeState(
                state=challenge.state,
                capabilities=challenge.capabilities,
                sent_at=challenge.sent_at,
                expires_at=expires_at,
                delivery_reason=challenge.delivery_reason or None,
            )
        ),
        callback_path=(
            f"/api/organizations/{connection.organization_id}/integration/v1/consent/"
        ),
    )
