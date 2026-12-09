"""Read-only event gates shared by signup admission and Discord presentation."""

from typing import Protocol

from django.db.models import Q

from events.constants import Commitment, EventState
from events.eligibility_contract.reasons import (
    EligibilityResult,
    Reason,
    ReasonCode,
    Severity,
)
from events.models import Event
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


def self_serve_open_q() -> Q:
    return Q(state=EventState.SIGNUPS_OPEN, allow_user_signups=True)


def self_serve_offered(event: SupportsAdmission) -> bool:
    """Whether signup posts show Sign Up and Tentative."""
    return self_serve_refusal(event) is None


def decline_offered(event: SupportsAdmission) -> bool:
    """Whether signup posts show Decline: players may drop out until the start."""
    return event.state in _PRE_START_STATES


def self_serve_refusal(event: SupportsAdmission) -> str | None:
    if event.state != EventState.SIGNUPS_OPEN:
        return NOT_ACCEPTING_MESSAGE
    if not event.allow_user_signups:
        return SELF_SERVE_DISABLED_MESSAGE
    return None


def event_gate_reasons(event: Event) -> tuple[Reason, ...]:
    reasons: list[Reason] = []
    if event.state != EventState.SIGNUPS_OPEN:
        reasons.append(
            Reason(
                code=ReasonCode.EVENT_NOT_ACCEPTING_SIGNUPS,
                severity=Severity.BLOCK,
                rule="event-signups-open",
                message=NOT_ACCEPTING_MESSAGE,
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
