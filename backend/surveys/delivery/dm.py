from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, TypeVar
from uuid import UUID, uuid4

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q

from discordbot.dm_keys import post_event_survey_key
from discordbot.dm_types import DM_STALE_CLAIM_S
from discordbot.models import DiscordDM, DMKind, DMStatus
from events.models import Event
from surveys.internal_schemas import (
    SurveyClaimBinding,
    SurveyDMPlan,
    SurveyDMReconciliation,
)
from surveys.models import EventSurvey, EventSurveySelectionState, SurveyInvitation
from surveys.schemas import MessagePurpose
from surveys.services.audience import eligible_user_ids
from surveys.services.lifecycle import _event_guard
from surveys.services.transactions import retry_locked

if TYPE_CHECKING:
    from discordbot.dm_ledger import DMClaim

Result = TypeVar("Result")
LEASE_SECONDS = 120
TERMINAL_STATES = {"delivered", "skipped", "failed", "suppressed"}


def _with_invitation(
    invitation_id: UUID,
    *,
    missing: Result,
    action: Callable[[SurveyInvitation], Result],
) -> Result:
    def operation() -> Result:
        event_id = (
            SurveyInvitation.objects.filter(pk=invitation_id)
            .values_list("survey__event_id", flat=True)
            .first()
        )
        if event_id is None:
            return missing
        with transaction.atomic():
            _event_guard(event_id)
            EventSurvey.objects.filter(surveyinvitation__pk=invitation_id).update(
                state_version=F("state_version") + 1
            )
            invitation = (
                SurveyInvitation.objects.select_related("survey", "user")
                .filter(pk=invitation_id)
                .first()
            )
            return missing if invitation is None else action(invitation)

    return retry_locked(operation)


def _active(
    invitation: SurveyInvitation, purpose: MessagePurpose, now: datetime
) -> bool:
    survey = invitation.survey
    if (
        invitation.submitted
        or invitation.suppressed
        or not survey.selection_active
        or not survey.future_invitations
        or survey.state != "open"
        or survey.event_id is None
        or survey.closes_at is None
        or now >= survey.closes_at
    ):
        return False
    if purpose == "reminder" and (
        survey.reminder_due_at is None or now < survey.reminder_due_at
    ):
        return False
    event = Event.objects.nocache().filter(pk=survey.event_id).first()
    return event is not None and invitation.user_id in eligible_user_ids(
        event, audience=survey.audience
    )


def _authorized(
    invitation: SurveyInvitation, binding: SurveyClaimBinding, now: datetime
) -> bool:
    until = getattr(invitation, f"{binding.purpose}_lease_until")
    return (
        getattr(invitation, f"{binding.purpose}_lease_token") == binding.fence
        and until is not None
        and now < until
        and _active(invitation, binding.purpose, now)
    )


def authorize_survey_dm(
    *, invitation_id: UUID, purpose: MessagePurpose, fence: UUID, now: datetime
) -> bool:
    binding = SurveyClaimBinding(
        invitation_id=invitation_id, purpose=purpose, fence=fence
    )
    return _with_invitation(
        invitation_id,
        missing=False,
        action=lambda invitation: _authorized(invitation, binding, now),
    )


def validate_survey_claim(req: DMClaim, *, now: datetime) -> None:
    binding = req.survey_claim
    if binding is None:
        raise ValueError("survey_claim_required")
    invitation = (
        SurveyInvitation.objects.select_related("survey", "user")
        .filter(pk=binding.invitation_id)
        .first()
    )
    if (
        invitation is None
        or not _authorized(invitation, binding, now)
        or req.idempotency_key
        != post_event_survey_key(
            invitation_id=binding.invitation_id, purpose=binding.purpose
        )
        or req.recipient_user_id != invitation.user_id
        or req.discord_user_id != (invitation.user.discordId or "")
        or req.organization_id != invitation.survey.organization_id
        or dict(req.context)
        != {"survey_id": str(invitation.survey_id), "purpose": binding.purpose}
        or req.subject_type is not None
        or req.subject_id is not None
        or req.tournament_log_id is not None
        or req.has_components
    ):
        raise ValueError("survey_claim_mismatch")


def _routing_matches(
    row: DiscordDM, invitation: SurveyInvitation, purpose: MessagePurpose
) -> bool:
    return (
        row.kind == DMKind.POST_EVENT_SURVEY
        and row.idempotency_key
        == post_event_survey_key(invitation_id=invitation.pk, purpose=purpose)
        and not row.has_components
        and row.survey_invitation_id == invitation.pk
        and row.survey_purpose == purpose
        and row.recipient_id == invitation.user_id
        and row.discord_user_id == (invitation.user.discordId or "")
        and row.organization_id == invitation.survey.organization_id
        and row.context == {"survey_id": str(invitation.survey_id), "purpose": purpose}
        and not row.subject_type
        and row.subject_id is None
        and row.tournament_log_id is None
    )


def _mark_delivery_started(
    invitation: SurveyInvitation, binding: SurveyClaimBinding
) -> None:
    EventSurveySelectionState.objects.filter(
        event_id=invitation.survey.event_id
    ).update(delivery_started=True)
    SurveyInvitation.objects.filter(
        pk=invitation.pk, **{f"{binding.purpose}_lease_token": binding.fence}
    ).update(**{f"{binding.purpose}_fence": F(f"{binding.purpose}_fence") + 1})


def mark_survey_sending(
    row: DiscordDM,
    *,
    claim_token: str,
    now: datetime,
    mark_started: Callable[[DiscordDM], bool],
) -> bool:
    if row.survey_invitation_id is None or row.survey_fence is None:
        return False
    binding = SurveyClaimBinding(
        invitation_id=row.survey_invitation_id,
        purpose=row.survey_purpose,
        fence=row.survey_fence,
    )

    def mark(invitation: SurveyInvitation) -> bool:
        if not _authorized(invitation, binding, now):
            return False
        # Re-read the same central claim after acquiring the event guard.
        current = DiscordDM.objects.filter(
            pk=row.pk,
            claim_token=claim_token,
            status=DMStatus.PENDING,
            survey_invitation_id=binding.invitation_id,
            survey_purpose=binding.purpose,
            survey_fence=binding.fence,
        ).first()
        if current is None or not _routing_matches(
            current, invitation, binding.purpose
        ):
            return False
        _mark_delivery_started(invitation, binding)
        return mark_started(current)

    return _with_invitation(binding.invitation_id, missing=False, action=mark)


def _reconcile(
    invitation: SurveyInvitation, purpose: MessagePurpose, now: datetime
) -> SurveyDMReconciliation:
    row = DiscordDM.objects.filter(
        idempotency_key=post_event_survey_key(
            invitation_id=invitation.pk, purpose=purpose
        )
    ).first()
    retry_at = None
    if row is None:
        state = "retry" if _active(invitation, purpose, now) else "stale"
    elif not _routing_matches(row, invitation, purpose):
        state = "failed"
    elif row.status == DMStatus.SENT:
        state = "delivered"
    elif row.status in {
        DMStatus.SKIPPED_TEST_MODE,
        DMStatus.SKIPPED_NO_DISCORD,
        DMStatus.SKIPPED_DISABLED,
    }:
        state = "skipped"
    elif row.status == DMStatus.UNKNOWN or (
        row.status == DMStatus.PENDING and row.send_started_at is not None
    ):
        state = "uncertain"
    elif row.status == DMStatus.FAILED:
        state = (
            "retry" if row.retryable and _active(invitation, purpose, now) else "failed"
        )
    elif row.status == DMStatus.PENDING:
        retry_at = row.claimed_at + timedelta(seconds=DM_STALE_CLAIM_S, microseconds=1)
        state = (
            "retry"
            if now >= retry_at and _active(invitation, purpose, now)
            else "pending"
        )
    else:
        state = "failed"
    _save_reconciliation(invitation, purpose, state, retry_at=retry_at, now=now)
    return SurveyDMReconciliation(
        state=state, retry_at=retry_at if state == "pending" else None
    )


def _save_reconciliation(
    invitation: SurveyInvitation,
    purpose: MessagePurpose,
    state: str,
    *,
    retry_at: datetime | None,
    now: datetime,
) -> None:
    values = {f"{purpose}_state": state}
    if state == "pending":
        values[f"{purpose}_lease_until"] = retry_at
    elif state == "uncertain":
        values[f"{purpose}_lease_until"] = now + timedelta(seconds=DM_STALE_CLAIM_S)
    elif state in {"retry", "stale"}:
        values[f"{purpose}_lease_until"] = now
    SurveyInvitation.objects.filter(pk=invitation.pk).update(**values)
    for name, value in values.items():
        setattr(invitation, name, value)


def finalize_survey_dm(
    *, invitation_id: UUID, purpose: MessagePurpose, fence: UUID, now: datetime
) -> SurveyDMReconciliation:
    def reconcile(invitation: SurveyInvitation) -> SurveyDMReconciliation:
        if getattr(invitation, f"{purpose}_lease_token") != fence:
            return SurveyDMReconciliation(state="stale")
        return _reconcile(invitation, purpose, now)

    return _with_invitation(
        invitation_id, missing=SurveyDMReconciliation(state="stale"), action=reconcile
    )


def _plan(
    invitation: SurveyInvitation, purpose: MessagePurpose, now: datetime
) -> SurveyDMPlan | None:
    if purpose == "reminder" and (
        invitation.survey.reminder_due_at is None
        or now < invitation.survey.reminder_due_at
    ):
        return None
    state = getattr(invitation, f"{purpose}_state")
    if state in TERMINAL_STATES:
        return None
    until = getattr(invitation, f"{purpose}_lease_until")
    if (
        state in {"leased", "pending", "uncertain"}
        and until is not None
        and now < until
    ):
        return None
    result = _reconcile(invitation, purpose, now)
    if result.state != "retry" or not _active(invitation, purpose, now):
        return None
    if purpose == "reminder" and invitation.invitation_state not in {
        "delivered",
        "skipped",
        "failed",
    }:
        return None
    fence = uuid4()
    SurveyInvitation.objects.filter(pk=invitation.pk).update(
        **{
            f"{purpose}_state": "leased",
            f"{purpose}_lease_token": fence,
            f"{purpose}_lease_until": now + timedelta(seconds=LEASE_SECONDS),
            f"{purpose}_fence": F(f"{purpose}_fence") + 1,
        }
    )
    survey = invitation.survey
    url = f"{settings.SITE_URL.rstrip('/')}/surveys/{invitation.pk}"
    title = survey.template_title.replace("\n", " ").replace("\r", " ")
    event_name = survey.event_name.replace("\n", " ").replace("\r", " ")
    return SurveyDMPlan(
        survey_id=survey.pk,
        survey_claim=SurveyClaimBinding(
            invitation_id=invitation.pk, purpose=purpose, fence=fence
        ),
        idempotency_key=post_event_survey_key(
            invitation_id=invitation.pk, purpose=purpose
        ),
        recipient_user_id=invitation.user_id,
        organization_id=survey.organization_id,
        discord_user_id=invitation.user.discordId or None,
        content=f"{'Survey reminder' if purpose == 'reminder' else 'Survey invitation'}: {title}\n{event_name}\nCloses {survey.closes_at.isoformat()}\n{url}",
    )


def plan_survey_dms(*, now: datetime, limit: int) -> tuple[SurveyDMPlan, ...]:
    if isinstance(limit, bool) or not 1 <= limit <= 100:
        raise ValueError("invalid_batch_limit")
    plans: list[SurveyDMPlan] = []
    active = Q(
        survey__state="open",
        survey__selection_active=True,
        survey__future_invitations=True,
        survey__closes_at__gt=now,
        submitted=False,
        suppressed=False,
    )
    invitation_due = (
        active
        & Q(
            invitation_state__in=["pending", "retry", "leased", "uncertain", "stale"],
            invitation_lease_token__isnull=True,
        )
    ) | Q(
        invitation_state__in=["leased", "pending", "uncertain", "retry"],
        invitation_lease_until__lte=now,
    )
    reminder_due = (
        active
        & Q(
            survey__reminder_due_at__lte=now,
            reminder_state__in=["pending", "retry", "leased", "uncertain", "stale"],
            reminder_lease_token__isnull=True,
        )
    ) | Q(
        reminder_state__in=["leased", "pending", "uncertain", "retry"],
        reminder_lease_until__lte=now,
    )
    candidates = (
        SurveyInvitation.objects.filter(invitation_due | reminder_due)
        .order_by("invitation_lease_until", "reminder_lease_until", "pk")
        .values_list("pk", flat=True)
    )
    # Bound database work as well as returned plans.
    for invitation_id in candidates[:limit]:
        for purpose in ("invitation", "reminder"):
            if len(plans) >= limit:
                return tuple(plans)
            plan = _with_invitation(
                invitation_id,
                missing=None,
                action=lambda invitation, purpose=purpose: _plan(
                    invitation, purpose, now
                ),
            )
            if plan is not None:
                plans.append(plan)
    return tuple(plans)
