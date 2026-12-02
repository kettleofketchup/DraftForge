import hashlib
import hmac
from datetime import datetime, timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone
from pydantic import TypeAdapter

from common.safe_http.origin import InvalidOriginError, canonical_origin
from org.api_connections.consent_limits import (
    ConsentLimitError,
    destination_keys,
    lock_destination_budgets,
    next_admission_at,
    operator_blocked,
    record_challenge_outcome,
)
from org.api_connections.consent_recovery import schedule_consent_reconciliation
from org.api_connections.consent_types import (
    CAPABILITIES,
    Capabilities,
    Capability,
    CapabilityConsentState,
    ConsentCapabilities,
    ConsentChallengeState,
    ConsentHello,
    ConsentState,
    RevocationReason,
)
from org.feature_keys import FeatureKey
from org.features import org_has_feature
from org.models import (
    OrgApiConnection,
    OrgApiConsentChallenge,
    OrgApiDestinationConsent,
    OrgApiPromotionAdoption,
    OrgApiToken,
    OrgLog,
)
from org.models_api_consent import OPEN_CHALLENGE_STATES
from org.permissions import has_org_admin_access
from telemetry.logging import get_logger

log = get_logger(__name__)

PROOF_ATTEMPTS = 5
PROOF_ERROR_STATUS: dict[str, int] = {
    "consent_challenge_invalid": 400,
    "consent_challenge_stale": 409,
    "consent_challenge_exhausted": 400,
    "capability_not_requested": 400,
    "feature_not_enabled": 403,
    "consent_origin_blocked": 409,
}
DESTINATION = OrgApiDestinationConsent.Source.DESTINATION
ATTESTED = OrgApiDestinationConsent.Source.OPERATOR_ATTESTED


def connection_origin(connection: OrgApiConnection) -> str | None:
    if not connection.outbound_base_url:
        return None
    try:
        return canonical_origin(connection.outbound_base_url)
    except InvalidOriginError:
        return None


def deployment_origin() -> str | None:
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
    return operator_blocked(
        origin, organization_id=organization_id, now=now or timezone.now()
    )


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
    capabilities: list[Capability] | None = None,
) -> None:
    current = _fresh(connection)
    if current is None:
        return
    rows = OrgApiDestinationConsent.objects.filter(connection=current)
    if destination_only:
        rows = rows.filter(source=DESTINATION)
    if token is not None:
        rows = rows.filter(token=token)
    if capabilities is not None:
        rows = rows.filter(capability__in=capabilities)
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
        if row.origin != deployment_origin():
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
                next_allowed_at=next_admission_at(connection, now=now),
            )
        ),
        callback_path=(
            f"/api/organizations/{connection.organization_id}/integration/v1/consent/"
        ),
    )


def challenge_binding_matches(
    connection: OrgApiConnection, challenge: OrgApiConsentChallenge
) -> bool:
    return (
        connection_origin(connection) == challenge.origin
        and connection.outbound_auth == challenge.outbound_auth
        and connection.outbound_generation == challenge.outbound_generation
        and connection.key_version == challenge.key_version
    )


def _consent_token(token: OrgApiToken) -> tuple[OrgApiConnection, OrgApiToken]:
    current = (
        OrgApiConnection.objects.select_for_update()
        .select_related("organization")
        .filter(pk=token.connection_id)
        .first()
    )
    key = OrgApiToken.objects.select_related("user").filter(pk=token.pk).first()
    if (
        current is None
        or key is None
        or key.revoked_at is not None
        or key.legacy_credential
        or current.legacy_multi_credential
        or key.connection_id != current.pk
        or key.organization_id != current.organization_id
        or current.archived_at is not None
        or not current.enabled
        or not current.inbound_enabled
        or not key.user.is_active
        or not has_org_admin_access(key.user, current.organization)
    ):
        raise ConsentLimitError("consent_requires_connection_key", status=403)
    return current, key


def _hello_error(
    current: OrgApiConnection,
    challenge: OrgApiConsentChallenge,
    payload: ConsentHello,
    now: datetime,
) -> str | None:
    matches = hmac.compare_digest(
        challenge.nonce_hash, hashlib.sha256(payload.challenge.encode()).hexdigest()
    )
    if (
        challenge.state not in {"sending", "delivered", "undelivered"}
        or challenge.failed_attempts >= PROOF_ATTEMPTS
        or challenge.sent_at is None
        or challenge.expires_at is None
        or challenge.expires_at <= now
        or not matches
        or current.public_ref != payload.connection_ref
    ):
        return "consent_challenge_invalid"
    if not challenge_binding_matches(current, challenge):
        return "consent_challenge_stale"
    if not set(payload.capabilities).issubset(challenge.capabilities):
        return "capability_not_requested"
    for capability in payload.capabilities:
        feature = (
            FeatureKey.PROMOTION
            if capability == "promotion_push"
            else FeatureKey.MMR_SYNC
        )
        if not org_has_feature(current.organization, feature):
            return "feature_not_enabled"
    if origin_blocked(
        challenge.origin, organization_id=current.organization_id, now=now
    ):
        return "consent_origin_blocked"
    return None


def grant_consent(token: OrgApiToken, payload: ConsentHello) -> ConsentState:
    payload = ConsentHello.model_validate(payload)
    error: str | None = None
    with transaction.atomic():
        current, key = _consent_token(token)
        challenge = current.consent_challenges.order_by("-created_at", "-pk").first()
        if challenge is None:
            raise ConsentLimitError("consent_challenge_invalid", status=400)
        origin, domain = destination_keys(challenge.origin)
        lock_destination_budgets(origin, domain)
        challenge = OrgApiConsentChallenge.objects.select_for_update().get(
            pk=challenge.pk
        )
        now = timezone.now()
        error = _hello_error(current, challenge, payload, now)
        if error is not None:
            if challenge.state != "consumed":
                challenge.failed_attempts = min(
                    PROOF_ATTEMPTS, challenge.failed_attempts + 1
                )
                if challenge.failed_attempts >= PROOF_ATTEMPTS and challenge.state in {
                    "queued",
                    "sending",
                    "delivered",
                }:
                    challenge.state = "exhausted"
                    error = "consent_challenge_exhausted"
                challenge.save(update_fields=["failed_attempts", "state"])
        else:
            record_challenge_outcome(challenge, state="consumed", now=now)
            _revoke(
                current,
                current.destination_consents.filter(
                    capability__in=payload.capabilities
                ),
                "superseded",
            )
            for capability in payload.capabilities:
                OrgApiDestinationConsent.objects.create(
                    connection=current,
                    capability=capability,
                    origin=challenge.origin,
                    outbound_auth=challenge.outbound_auth,
                    outbound_generation=challenge.outbound_generation,
                    key_version=challenge.key_version,
                    token=key,
                    token_prefix=key.prefix,
                    challenge=challenge,
                    source=DESTINATION,
                    granted_at=now,
                    expires_at=now + timedelta(days=30),
                )
            OrgLog.objects.create(
                organization_id=current.organization_id,
                actor=key.user,
                action="api_connection_consent_granted",
                details={
                    "connection_id": current.pk,
                    "capabilities": payload.capabilities,
                },
            )
            transaction.on_commit(
                lambda: log.info(
                    "api_connection_consent_granted",
                    system="org",
                    subsystem="api_connections",
                    org_id=current.organization_id,
                    connection_id=current.pk,
                    capabilities=payload.capabilities,
                )
            )
            schedule_consent_reconciliation(current.pk, payload.capabilities)
        result = consent_state(current)
    if error is not None:
        log.info(
            "integration_consent_rejected",
            system="org",
            subsystem="integration",
            org_id=token.organization_id,
            connection_id=token.connection_id,
            code=error,
        )
        raise ConsentLimitError(error, status=PROOF_ERROR_STATUS[error])
    return result


@transaction.atomic
def withdraw_consent(
    token: OrgApiToken, capabilities: list[Capability]
) -> ConsentState:
    capabilities = TypeAdapter(Capabilities).validate_python(capabilities)
    current, _ = _consent_token(token)
    _revoke(
        current,
        current.destination_consents.filter(capability__in=capabilities),
        "withdrawn",
    )
    return consent_state(current)
