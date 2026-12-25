"""Read-only event gates shared by signup admission and Discord presentation."""

from datetime import datetime
from typing import Protocol

from django.db.models import Q
from django.utils import timezone

from events.constants import Commitment, EventState, SignupCloseMode
from events.eligibility_contract.reasons import (
    EligibilityResult,
    Reason,
    ReasonCode,
    Severity,
)
from events.models import Event
from events.signup_windows import accepting_states, closes_at
from telemetry.logging import get_logger

NOT_ACCEPTING_MESSAGE = "Event is not accepting signups."
SELF_SERVE_DISABLED_MESSAGE = (
    "Self sign-ups are disabled for this event; ask an organizer to add you."
)


_PRE_START_STATES: frozenset[str] = frozenset(
    {EventState.UPCOMING, EventState.SIGNUPS_OPEN, EventState.ROLL_CALL}
)


class SupportsAdmission(Protocol):
    state: str
    allow_user_signups: bool
    scheduled_at: datetime
    ends_at: datetime | None
    signups_open_at: datetime | None
    signup_close_mode: str
    staff_signup_lead_minutes: int | None
    contributor_signup_lead_minutes: int | None
    signup_deadline_hours: int | None


def self_serve_open_q() -> Q:
    """Events whose state accepts self sign-ups under their close mode."""
    late_modes = [SignupCloseMode.START, SignupCloseMode.END]
    return Q(allow_user_signups=True) & (
        Q(state=EventState.SIGNUPS_OPEN)
        | Q(state=EventState.ROLL_CALL, signup_close_mode__in=late_modes)
        | Q(state=EventState.IN_PROGRESS, signup_close_mode=SignupCloseMode.END)
    )


def self_serve_offered(event: SupportsAdmission, now: datetime | None = None) -> bool:
    """Whether signup posts show the Sign Up and Maybe buttons."""
    if self_serve_refusal(event) is not None:
        return False
    closed = closes_at(event)
    return closed is None or (now or timezone.now()) < closed


def decline_offered(event: SupportsAdmission) -> bool:
    """Whether signup posts show Decline: players may drop out until the start."""
    return event.state in _PRE_START_STATES


def self_serve_refusal(event: SupportsAdmission) -> str | None:
    if event.state not in accepting_states(event):
        return NOT_ACCEPTING_MESSAGE
    if not event.allow_user_signups:
        return SELF_SERVE_DISABLED_MESSAGE
    return None


def event_gate_reasons(
    event: Event, *, opens_at: datetime | None = None
) -> tuple[Reason, ...]:
    """User-agnostic state and flag gates; ``opens_at`` names the member's window."""
    reasons: list[Reason] = []
    if event.state not in accepting_states(event):
        reasons.append(
            Reason(
                code=ReasonCode.EVENT_NOT_ACCEPTING_SIGNUPS,
                severity=Severity.BLOCK,
                rule="event-signups-open",
                message=NOT_ACCEPTING_MESSAGE,
                params={"available_at": opens_at.isoformat()} if opens_at else {},
            )
        )
    if not event.allow_user_signups:
        reasons.append(
            Reason(
                code=ReasonCode.USER_SIGNUPS_DISABLED,
                severity=Severity.BLOCK,
                rule="allow-user-signups",
                message=SELF_SERVE_DISABLED_MESSAGE,
            )
        )
    return tuple(reasons)


def log_signup_refused(
    event: Event,
    result: EligibilityResult,
    *,
    intent: Commitment,
    user_id: int | None = None,
    means: str = "",
    correlation_id: str = "",
) -> None:
    get_logger(__name__).info(
        "signup_refused",
        system="events",
        subsystem="eligibility",
        tags=["events", "signup"],
        tags_csv="events,signup",
        event_id=event.pk,
        user_id=user_id,
        intent=str(intent),
        means=str(means),
        codes=result.codes,
        correlation_id=correlation_id,
    )
