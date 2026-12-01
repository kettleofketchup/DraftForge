from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone
from pydantic import ValidationError
from rest_framework.exceptions import PermissionDenied

from app.models import CustomUser
from config.tasks_org_api_sync import org_api_consent_reconcile, org_api_sync_sweep
from org.api_connections.consent_limits import ConsentLimitError
from org.api_connections.consent_types import (
    CAPABILITIES,
    Capability,
    ConsentAttestation,
    ConsentState,
)
from org.api_connections.promotion_stream import lock_org
from org.models import (
    OrgApiConnection,
    OrgApiConsentChallenge,
    OrgApiDestinationConsent,
    OrgApiMmrDelivery,
    OrgApiPromotionAdoption,
    OrgLog,
)
from org.models_promotion_sync import OutboxState, PromotionContactOutbox
from telemetry.logging import get_logger

log = get_logger(__name__)
CONSENT_REQUIRED = "destination_consent_required"


def schedule_consent_reconciliation(
    connection_id: int, capabilities: list[Capability]
) -> None:
    requested = list(capabilities)
    transaction.on_commit(
        lambda: org_api_consent_reconcile.delay(connection_id, requested), robust=True
    )


def reconcile_consent(
    connection_id: int, capabilities: list[Capability]
) -> dict[str, int]:
    # Consent imports the scheduler here; defer its authority cycle until execution.
    from org.api_connections.authority import assert_connection_authority
    from org.api_connections.consent import connection_origin

    released: dict[Capability, int] = {"mmr_push": 0, "promotion_push": 0}
    org_id = (
        OrgApiConnection.objects.filter(pk=connection_id)
        .values_list("organization_id", flat=True)
        .first()
    )
    if org_id is None:
        return released
    with transaction.atomic():
        lock_org(org_id)
        current = (
            OrgApiConnection.objects.select_for_update()
            .filter(pk=connection_id)
            .first()
        )
        if current is None:
            return released
        now = timezone.now()
        for capability in released:
            if capability not in capabilities:
                continue
            try:
                assert_connection_authority(current, direction=capability)
            except PermissionDenied:
                continue
            if capability == "mmr_push":
                released[capability] = OrgApiMmrDelivery.objects.filter(
                    connection=current,
                    state=OrgApiMmrDelivery.State.PAUSED,
                    last_reason=CONSENT_REQUIRED,
                    destination_origin=connection_origin(current),
                    org_user__isnull=False,
                ).update(
                    state=OrgApiMmrDelivery.State.RETRY,
                    due_at=now,
                    lease_token=None,
                    lease_expires_at=None,
                    last_reason="",
                    config_version=current.config_version,
                    updated_at=now,
                )
            elif OrgApiPromotionAdoption.objects.filter(
                organization_id=org_id, connection=current
            ).exists():
                released[capability] = PromotionContactOutbox.objects.filter(
                    organization_id=org_id,
                    connection=current,
                    state=OutboxState.PAUSED,
                    last_reason=CONSENT_REQUIRED,
                ).update(
                    state=OutboxState.PENDING,
                    due_at=now,
                    lease_token=None,
                    lease_expires_at=None,
                    last_reason="",
                    updated_at=now,
                )
        transaction.on_commit(lambda: org_api_sync_sweep.delay(), robust=True)
    log.info(
        "api_connection_consent_reconciled",
        system="org",
        subsystem="api_connections",
        org_id=org_id,
        connection_id=connection_id,
        released=released,
    )
    return released


RENEWAL_LEAD = timedelta(days=7)
RENEWAL_RETRY = timedelta(days=1)
CONSENT_LIFETIME = timedelta(days=30)


def _principal_id(connection: OrgApiConnection) -> int | None:
    if connection.outbound_auth == "none":
        return connection.outbound_authorizer_id
    return connection.outbound_credential_owner_id


def queue_consent_renewals(*, now: datetime | None = None) -> int:
    # Consent and challenges import this module for reconciliation scheduling.
    from org.api_connections.consent import consent_is_valid
    from org.api_connections.consent_challenges import request_consent

    now = now or timezone.now()
    due = (
        OrgApiDestinationConsent.objects.filter(
            source=OrgApiDestinationConsent.Source.DESTINATION,
            revoked_at__isnull=True,
            expires_at__gt=now,
            expires_at__lte=now + RENEWAL_LEAD,
            connection__archived_at__isnull=True,
            connection__enabled=True,
        )
        .exclude(
            connection_id__in=OrgApiConsentChallenge.objects.filter(
                is_renewal=True, created_at__gt=now - RENEWAL_RETRY
            ).values("connection_id")
        )
        .values_list("connection_id", "capability")
        .order_by("expires_at", "pk")
    )
    wanted: dict[int, list[Capability]] = {}
    for connection_id, capability in due:
        wanted.setdefault(connection_id, []).append(capability)
    queued = 0
    for connection_id, requested in wanted.items():
        connection = OrgApiConnection.objects.filter(pk=connection_id).first()
        if connection is None:
            continue
        capabilities = [
            capability
            for capability in CAPABILITIES
            if capability in requested
            and getattr(connection, f"{capability}_enabled")
            and consent_is_valid(connection, capability, now)
        ]
        principal = CustomUser.objects.filter(pk=_principal_id(connection)).first()
        if not capabilities or principal is None:
            continue
        try:
            request_consent(
                connection,
                capabilities,
                principal,
                config_version=connection.config_version,
                is_renewal=True,
            )
        except (ConsentLimitError, PermissionDenied) as exc:
            log.info(
                "api_connection_consent_renewal_skipped",
                system="org",
                subsystem="api_connections",
                org_id=connection.organization_id,
                connection_id=connection.pk,
                reason=getattr(exc, "code", "not_permitted"),
            )
            continue
        queued += 1
    if queued:
        transaction.on_commit(lambda: org_api_sync_sweep.delay(), robust=True)
    log.info(
        "api_connection_consent_renewals_queued",
        system="org",
        subsystem="api_connections",
        due=len(wanted),
        queued=queued,
    )
    return queued


def attest_destination_consent(
    connection: OrgApiConnection,
    *,
    capability: Capability,
    reason: str,
    actor: CustomUser | None = None,
) -> ConsentState:
    # Consent imports this module for reconciliation scheduling.
    from org.api_connections.consent import (
        connection_origin,
        consent_state,
        deployment_origin,
        origin_blocked,
        revoke_consents,
    )

    try:
        request = ConsentAttestation.model_validate(
            {"capability": capability, "reason": reason}
        )
    except ValidationError:
        raise ConsentLimitError("attestation_invalid", status=400) from None
    if actor is not None and not (actor.is_active and actor.is_superuser):
        raise ConsentLimitError("operator_required", status=403)
    with transaction.atomic():
        lock_org(connection.organization_id)
        current = (
            OrgApiConnection.objects.select_for_update()
            .filter(pk=connection.pk, archived_at__isnull=True)
            .first()
        )
        now = timezone.now()
        origin = None if current is None else connection_origin(current)
        if (
            current is None
            or origin is None
            or origin != deployment_origin()
            or not OrgApiPromotionAdoption.objects.filter(
                organization_id=current.organization_id, connection_id=current.pk
            ).exists()
        ):
            raise ConsentLimitError("attestation_not_allowed", status=409)
        if origin_blocked(origin, organization_id=current.organization_id, now=now):
            raise ConsentLimitError("consent_origin_blocked", status=409)
        revoke_consents(current, reason="superseded", capabilities=[request.capability])
        row = OrgApiDestinationConsent.objects.create(
            connection=current,
            capability=request.capability,
            origin=origin,
            outbound_auth=current.outbound_auth,
            outbound_generation=current.outbound_generation,
            key_version=current.key_version,
            source=OrgApiDestinationConsent.Source.OPERATOR_ATTESTED,
            attested_by=actor,
            attested_reason=request.reason,
            granted_at=now,
            expires_at=now + CONSENT_LIFETIME,
        )
        OrgLog.objects.create(
            organization_id=current.organization_id,
            actor=actor,
            action="api_connection_consent_attested",
            details={
                "connection_id": current.pk,
                "capability": request.capability,
                "reason": request.reason,
                "expires_at": row.expires_at.isoformat(),
            },
        )
        transaction.on_commit(
            lambda: log.info(
                "api_connection_consent_attested",
                system="org",
                subsystem="api_connections",
                org_id=current.organization_id,
                connection_id=current.pk,
                capability=request.capability,
                operator_id=actor.pk if actor is not None else None,
            )
        )
        schedule_consent_reconciliation(current.pk, [request.capability])
        return consent_state(current, now=now)
