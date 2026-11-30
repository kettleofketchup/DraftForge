from django.db import transaction
from django.utils import timezone

from app.models import CustomUser
from common.safe_http.client import public_origin
from common.safe_http.origin import InvalidOriginError
from common.safe_http.tls import SafeHttpError
from org.api_connections.consent import connection_origin, consent_is_valid
from org.api_connections.consent_limits import (
    ConsentLimitError,
    check_admission_limits,
    check_suppression,
    destination_keys,
    lock_destination_budgets,
)
from org.api_connections.consent_types import Capability, ConsentChallengeRequest
from org.feature_errors import not_permitted, require_feature, require_org_admin
from org.feature_keys import FeatureKey
from org.models import (
    OrgApiConnection,
    OrgApiConsentChallenge,
    OrgApiRunCheckpoint,
    OrgApiSyncRun,
    OrgLog,
)
from telemetry.logging import get_logger

log = get_logger(__name__)
FEATURES: dict[Capability, FeatureKey] = {
    "mmr_pull": FeatureKey.MMR_SYNC,
    "mmr_push": FeatureKey.MMR_SYNC,
    "promotion_push": FeatureKey.PROMOTION,
}


def _check_connection(current: OrgApiConnection, config_version: int) -> None:
    if current.config_version != config_version:
        raise ConsentLimitError("configuration_changed", status=409)
    if current.archived_at is not None:
        raise ConsentLimitError("connection_archived", status=409)
    if not current.enabled:
        raise ConsentLimitError("connection_disabled", status=409)
    if not current.inbound_enabled:
        raise ConsentLimitError("inbound_disabled", status=409)
    if (
        current.legacy_multi_credential
        or not current.tokens.filter(
            revoked_at__isnull=True, legacy_credential=False
        ).exists()
    ):
        raise ConsentLimitError("consent_requires_connection_key", status=409)


def _check_actor(
    actor: CustomUser, current: OrgApiConnection, capabilities: list[Capability]
) -> None:
    if not actor.is_active:
        raise not_permitted()
    require_org_admin(actor, current.organization, None)
    for capability in capabilities:
        require_feature(current.organization, FEATURES[capability])


def request_consent(
    connection: OrgApiConnection,
    capabilities: list[Capability],
    actor: CustomUser,
    *,
    config_version: int,
    is_renewal: bool = False,
) -> OrgApiSyncRun:
    request = ConsentChallengeRequest.model_validate(
        {"config_version": config_version, "capabilities": capabilities}
    )
    snapshot = OrgApiConnection.objects.select_related("organization").get(
        pk=connection.pk
    )
    actor = CustomUser.objects.get(pk=actor.pk)
    _check_actor(actor, snapshot, request.capabilities)
    _check_connection(snapshot, request.config_version)
    try:
        origin, domain = destination_keys(snapshot.outbound_base_url)
    except InvalidOriginError:
        raise ConsentLimitError("invalid_url", status=400) from None
    check_suppression(
        snapshot,
        origin=origin,
        domain=domain,
        now=timezone.now(),
        is_renewal=is_renewal,
    )
    try:
        resolved = public_origin(snapshot.outbound_base_url)
    except SafeHttpError:
        raise ConsentLimitError("invalid_url", status=400) from None
    with transaction.atomic():
        return _admit(snapshot, request, actor, resolved, is_renewal=is_renewal)


def _admit(
    snapshot: OrgApiConnection,
    request: ConsentChallengeRequest,
    actor: CustomUser,
    resolved: str,
    *,
    is_renewal: bool,
) -> OrgApiSyncRun:
    current = (
        OrgApiConnection.objects.select_for_update()
        .select_related("organization")
        .get(pk=snapshot.pk)
    )
    actor = CustomUser.objects.get(pk=actor.pk)
    _check_actor(actor, current, request.capabilities)
    _check_connection(current, request.config_version)
    origin, domain = destination_keys(resolved)
    if connection_origin(current) != origin:
        raise ConsentLimitError("configuration_changed", status=409)
    now = timezone.now()
    budgets = lock_destination_budgets(origin, domain)
    check_suppression(
        current, origin=origin, domain=domain, now=now, is_renewal=is_renewal
    )
    if is_renewal and not all(
        consent_is_valid(current, capability, now)
        for capability in request.capabilities
    ):
        raise ConsentLimitError("consent_renewal_invalid", status=409)
    check_admission_limits(
        current,
        origin=origin,
        domain=domain,
        now=now,
        is_renewal=is_renewal,
        budgets=budgets,
    )
    challenge = OrgApiConsentChallenge.objects.create(
        connection=current,
        organization_id=current.organization_id,
        origin=origin,
        registrable_domain=domain,
        capabilities=request.capabilities,
        outbound_auth=current.outbound_auth,
        outbound_generation=current.outbound_generation,
        key_version=current.key_version,
        requested_by=actor,
        is_renewal=is_renewal,
        created_at=now,
    )
    run = OrgApiSyncRun.objects.create(
        id=challenge.pk,
        organization_id=current.organization_id,
        connection=current,
        kind=OrgApiSyncRun.Kind.CONSENT_CHALLENGE,
        requester=actor,
        config_version=current.config_version,
        created_at=now,
    )
    OrgApiRunCheckpoint.objects.create(run=run)
    for budget in budgets:
        budget.last_sent_at = now
        budget.save(update_fields=["last_sent_at", "updated_at"])
    OrgLog.objects.create(
        organization_id=current.organization_id,
        actor=actor,
        action="api_connection_consent_requested",
        details={
            "connection_id": current.pk,
            "run_id": str(run.pk),
            "capabilities": request.capabilities,
        },
    )
    transaction.on_commit(
        lambda: log.info(
            "api_connection_consent_requested",
            system="org",
            subsystem="api_connections",
            org_id=current.organization_id,
            connection_id=current.pk,
            run_id=str(run.pk),
            capabilities=request.capabilities,
            is_renewal=is_renewal,
        )
    )
    return run
