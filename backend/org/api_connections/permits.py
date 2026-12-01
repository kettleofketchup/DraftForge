from django.db import transaction
from django.utils import timezone

from app.models import CustomUser
from common.safe_http.origin import canonical_origin
from common.safe_http.permit import OutboundPermit
from org.api_connections.authority import (
    DIRECTION_FEATURES,
    assert_connection_authority,
)
from org.api_connections.consent import challenge_binding_matches
from org.api_connections.consent_limits import ConsentLimitError, check_suppression
from org.api_connections.consent_types import Capability
from org.feature_errors import not_permitted, require_feature, require_org_admin
from org.models import OrgApiConnection, OrgApiConsentChallenge


@transaction.atomic
def permit_for(
    connection: OrgApiConnection,
    direction: Capability,
    requester: CustomUser | None = None,
    testing: bool = False,
) -> OutboundPermit:
    current = OrgApiConnection.objects.select_for_update().get(pk=connection.pk)
    assert_connection_authority(
        current, direction=direction, requester=requester, testing=testing
    )
    return OutboundPermit(
        origin=canonical_origin(current.outbound_base_url),
        purpose="org_connection",
        connection_id=current.pk,
    )


@transaction.atomic
def permit_for_challenge(challenge: OrgApiConsentChallenge) -> OutboundPermit:
    current = (
        OrgApiConnection.objects.select_for_update()
        .select_related("organization")
        .get(pk=challenge.connection_id)
    )
    proof = OrgApiConsentChallenge.objects.get(pk=challenge.pk)
    now = timezone.now()
    if not challenge_binding_matches(current, proof):
        raise ConsentLimitError("consent_challenge_stale", status=409)
    if (
        proof.state != "sending"
        or not proof.nonce_hash
        or proof.sent_at is None
        or proof.expires_at is None
        or proof.expires_at <= now
        or current.archived_at is not None
        or not current.enabled
        or not current.inbound_enabled
        or current.legacy_multi_credential
        or not current.tokens.filter(
            revoked_at__isnull=True, legacy_credential=False
        ).exists()
    ):
        raise ConsentLimitError("consent_challenge_invalid", status=409)
    actor = CustomUser.objects.filter(pk=proof.requested_by_id).first()
    if actor is None or not actor.is_active:
        raise not_permitted()
    require_org_admin(actor, current.organization, None)
    for capability in proof.capabilities:
        require_feature(current.organization, DIRECTION_FEATURES[capability])
    check_suppression(
        current,
        origin=proof.origin,
        domain=proof.registrable_domain,
        now=now,
        is_renewal=proof.is_renewal,
    )
    return OutboundPermit(
        origin=proof.origin, purpose="consent_challenge", connection_id=current.pk
    )
