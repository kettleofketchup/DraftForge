import hashlib
import secrets
import time
from datetime import datetime, timedelta
from uuid import UUID

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from app.models import CustomUser
from common.safe_http.client import public_origin, request_bytes
from common.safe_http.origin import InvalidOriginError
from common.safe_http.tls import SafeHttpError
from common.safe_http.types import SafeHttpRequest
from org.api_connections.consent import (
    challenge_binding_matches,
    connection_origin,
    consent_is_valid,
)
from org.api_connections.consent_limits import (
    MINUTE,
    PROOF_WINDOW,
    ConsentLimitError,
    check_admission_limits,
    check_suppression,
    destination_keys,
    lock_destination_budgets,
    record_challenge_outcome,
)
from org.api_connections.consent_types import (
    CHALLENGE_PATH,
    Capability,
    ConsentChallengePayload,
    ConsentChallengeRequest,
)
from org.api_connections.limits import OUTBOUND_REQUESTS_PER_ORG
from org.api_connections.permits import permit_for_challenge
from org.api_connections.runs import (
    ACTIVE_STATES,
    fenced_runs,
    finish_run,
    lock_fenced_run,
    lock_organization,
    outbound_busy,
    renew_lease,
)
from org.api_connections.types import StepResult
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
    if is_renewal:
        recent = (
            current.consent_challenges.filter(
                is_renewal=True, created_at__gt=now - timedelta(days=1)
            )
            .order_by("-created_at")
            .first()
        )
        if recent is not None:
            raise ConsentLimitError(
                "consent_cooldown",
                next_allowed_at=recent.created_at + timedelta(days=1),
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


CHALLENGE_SECONDS = 5
CHALLENGE_BYTES = 4096


def _prior_reservation(challenge: OrgApiConsentChallenge, now: datetime) -> bool:
    pending = OrgApiConsentChallenge.objects.filter(
        Q(origin=challenge.origin) | Q(registrable_domain=challenge.registrable_domain),
        state="queued",
        created_at__gt=now - PROOF_WINDOW,
    ).exclude(pk=challenge.pk)
    if challenge.is_renewal:
        pending = pending.filter(is_renewal=True)
    else:
        if pending.filter(is_renewal=True).exists():
            return True
    return pending.filter(
        Q(created_at__lt=challenge.created_at)
        | Q(created_at=challenge.created_at, pk__lt=challenge.pk)
    ).exists()


def _begin_send(
    run_id: UUID, fence: UUID
) -> tuple[OrgApiConsentChallenge, ConsentChallengePayload] | StepResult:
    with transaction.atomic():
        snapshot = OrgApiConsentChallenge.objects.filter(pk=run_id).first()
        if snapshot is None:
            raise ConsentLimitError("consent_challenge_invalid", status=409)
        current = (
            OrgApiConnection.objects.select_for_update()
            .select_related("organization")
            .get(pk=snapshot.connection_id)
        )
        budgets = lock_destination_budgets(snapshot.origin, snapshot.registrable_domain)
        challenge = OrgApiConsentChallenge.objects.select_for_update().get(pk=run_id)
        run = lock_fenced_run(run_id, fence)
        if run is None:
            return StepResult("queued", False, "stale_fence")
        now = timezone.now()
        if challenge.state != "queued" or run.request_count:
            return StepResult(run.state, False, "consent_challenge_inflight")
        if challenge.created_at + PROOF_WINDOW <= now:
            raise ConsentLimitError("consent_challenge_invalid", status=409)
        if not challenge_binding_matches(current, challenge):
            raise ConsentLimitError("consent_challenge_stale", status=409)
        _check_connection(current, current.config_version)
        actor = CustomUser.objects.filter(pk=challenge.requested_by_id).first()
        if actor is None:
            raise not_permitted()
        _check_actor(actor, current, challenge.capabilities)
        check_admission_limits(
            current,
            origin=challenge.origin,
            domain=challenge.registrable_domain,
            now=now,
            is_renewal=challenge.is_renewal,
            budgets=budgets,
            exclude_challenge=challenge,
        )
        if challenge.is_renewal and not all(
            consent_is_valid(current, capability, now)
            for capability in challenge.capabilities
        ):
            raise ConsentLimitError("consent_renewal_invalid", status=409)
        if _prior_reservation(challenge, now):
            raise ConsentLimitError(
                "consent_origin_limited", next_allowed_at=now + MINUTE
            )
        lock_organization(run.organization_id)
        if (
            outbound_busy(run.organization_id, now, exclude_run=run.pk)
            >= OUTBOUND_REQUESTS_PER_ORG
        ):
            raise ConsentLimitError("org_busy", next_allowed_at=now + MINUTE)
        nonce = "dfc_" + secrets.token_urlsafe(32)
        challenge.nonce_hash = hashlib.sha256(nonce.encode()).hexdigest()
        challenge.sent_at = now
        challenge.expires_at = now + PROOF_WINDOW
        challenge.state = "sending"
        challenge.save(update_fields=["nonce_hash", "sent_at", "expires_at", "state"])
        for budget in budgets:
            budget.last_sent_at = now
            budget.save(update_fields=["last_sent_at", "updated_at"])
        run.state = "running"
        run.started_at = run.started_at or now
        run.request_count += 1
        renew_lease(run)
        run.save(
            update_fields=["state", "started_at", "request_count", "lease_expires_at"]
        )
        OrgApiRunCheckpoint.objects.filter(run=run).update(phase="fetch_inflight")
        return challenge, ConsentChallengePayload(
            type="draftforge.consent_challenge",
            version=1,
            challenge=nonce,
            connection_ref=current.public_ref,
            organization_id=current.organization_id,
            capabilities=challenge.capabilities,
            expires_at=challenge.expires_at,
        )


def _refused(
    run_id: UUID, fence: UUID, code: str, next_at: datetime | None = None
) -> StepResult:
    challenge = OrgApiConsentChallenge.objects.filter(pk=run_id).first()
    if (
        next_at is not None
        and challenge is not None
        and next_at < challenge.created_at + PROOF_WINDOW
    ):
        # Retain the fence until due so claim_work cannot immediately spin on it.
        fenced_runs(run_id, fence).update(lease_expires_at=next_at)
        return StepResult("queued", False, code)
    OrgApiConsentChallenge.objects.filter(pk=run_id, state="queued").update(
        state="expired", delivery_reason="rejected"
    )
    finished = finish_run(run_id, fence, state="canceled", error_code=code)
    return StepResult(finished.state if finished else "canceled", False, code)


def send_consent_challenge(run_id: UUID, fence: UUID) -> StepResult:
    try:
        prepared = _begin_send(run_id, fence)
    except ConsentLimitError as exc:
        return _refused(run_id, fence, exc.code, exc.next_allowed_at)
    except PermissionDenied as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        return _refused(run_id, fence, str(detail.get("code", "not_permitted")))
    if isinstance(prepared, StepResult):
        if prepared.error_code == "consent_challenge_inflight":
            finish_run(
                run_id, fence, state="failed", error_code="consent_challenge_inflight"
            )
        return prepared
    challenge, payload = prepared
    request = SafeHttpRequest(
        url=challenge.origin + CHALLENGE_PATH,
        method="POST",
        auth="none",
        body=payload.model_dump(mode="json"),
        user_agent="DraftForge-Consent/1",
    )
    state, reason, status_class = "undelivered", "unreachable", None
    try:
        permit = permit_for_challenge(challenge)
        response = request_bytes(
            request,
            permit=permit,
            deadline=time.monotonic() + CHALLENGE_SECONDS,
            max_bytes=CHALLENGE_BYTES,
        )
        status_class = response.status // 100
        if 200 <= response.status < 300:
            state, reason = "delivered", ""
        elif response.status in (401, 403, 404):
            state, reason = "unknown_connection", "rejected"
        elif response.status == 410:
            state, reason = "opted_out", "rejected"
        else:
            reason = "rejected"
        del response
    except SafeHttpError as exc:
        reason = "timeout" if exc.code == "deadline_exceeded" else "unreachable"
    except (ConsentLimitError, PermissionDenied):
        reason = "rejected"
    finally:
        del request, payload
    if state == "delivered":
        OrgApiConsentChallenge.objects.filter(
            pk=run_id, state__in=["sending", "exhausted"]
        ).update(state=state, delivery_reason=reason)
    else:
        record_challenge_outcome(
            challenge,
            state=state,
            reason=reason,
            expected_states=("sending", "exhausted"),
        )
    challenge.refresh_from_db()
    success = challenge.state in {"delivered", "consumed"}
    code = "" if success else "consent_challenge_" + challenge.state
    finish_run(
        run_id, fence, state="succeeded" if success else "failed", error_code=code
    )
    log.info(
        "api_connection_consent_challenge_sent",
        system="org",
        subsystem="api_connections",
        org_id=challenge.organization_id,
        connection_id=challenge.connection_id,
        state=challenge.state,
        status_class=status_class,
    )
    return StepResult("succeeded" if success else "failed", False, code or None)


def _cancel_run(run_id: UUID, now: datetime) -> None:
    OrgApiSyncRun.objects.filter(pk=run_id, state__in=ACTIVE_STATES).update(
        state="canceled",
        error_code="consent_challenge_expired",
        finished_at=now,
        lease_token=None,
        lease_expires_at=None,
    )


def expire_challenges(*, now: datetime | None = None) -> int:
    now = now or timezone.now()
    expired = 0
    for challenge_id in OrgApiConsentChallenge.objects.filter(
        state="queued", created_at__lte=now - PROOF_WINDOW
    ).values_list("pk", flat=True):
        if OrgApiConsentChallenge.objects.filter(
            pk=challenge_id, state="queued"
        ).update(state="expired", delivery_reason="not_sent"):
            expired += 1
            _cancel_run(challenge_id, now)
    for challenge in OrgApiConsentChallenge.objects.filter(
        state__in=["sending", "delivered", "undelivered", "exhausted"],
        expires_at__lte=now,
    ).order_by("created_at"):
        if record_challenge_outcome(challenge, state="expired", now=now):
            expired += 1
            _cancel_run(challenge.pk, now)
    return expired
