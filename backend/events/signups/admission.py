"""Whether members may add themselves to an event (self-serve signups)."""

from typing import Protocol

from django.db.models import Q

from app.models import CustomUser
from events.constants import Commitment, EventState, SignupStatus
from events.eligibility.evaluate import evaluate_signup
from events.eligibility.reasons import EligibilityResult
from events.models import Event, EventSignup
from events.ready_check_constants import DROPPED_SIGNUP_MESSAGE
from org.standing.cache import StandingCache
from telemetry.logging import get_logger

log = get_logger(__name__)

NOT_ACCEPTING_MESSAGE = "Event is not accepting signups."
SELF_SERVE_DISABLED_MESSAGE = (
    "Self sign-ups are disabled for this event; ask an organizer to add you."
)
ALREADY_SIGNED_UP_MESSAGE = "User has already signed up for this event."
ALREADY_TENTATIVE_MESSAGE = "Already marked as tentative"

RETURNABLE_STATUSES: frozenset[str] = frozenset(
    {SignupStatus.CANCELLED, SignupStatus.REJECTED, SignupStatus.TENTATIVE}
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


class SignupRefused(ValueError):
    """Self sign-up refused by a blocking eligibility reason."""

    def __init__(self, message: str, result: EligibilityResult) -> None:
        super().__init__(message)
        self.result = result


def ensure_self_serve(
    event: Event,
    user: CustomUser,
    *,
    intent: Commitment = Commitment.MAIN,
    standing_cache: StandingCache | None = None,
) -> None:
    """Raise ValueError when ``user`` may not add themselves to ``event``."""
    reason = self_serve_refusal(event)
    if reason is not None:
        log.info(
            "signup_self_serve_refused",
            system="events",
            subsystem="services",
            tags=["events", "signup"],
            tags_csv="events,signup",
            event_id=event.pk,
            user_id=user.pk,
            reason=reason,
        )
        raise ValueError(reason)
    result = evaluate_signup(event, user, intent=intent, standing_cache=standing_cache)
    if result.admissible:
        return
    log.info(
        "signup_eligibility_refused",
        system="events",
        subsystem="services",
        event_id=event.pk,
        user_id=user.pk,
        codes=result.codes,
    )
    raise SignupRefused(result.blocking[0].message, result)


def refusal_for_existing(
    existing: EventSignup | None, *, intent: Commitment = Commitment.MAIN
) -> str | None:
    """Why ``existing`` stops a self-serve signup with ``intent``, or None."""
    if existing is None:
        return None
    if existing.status == SignupStatus.DROPPED:
        return DROPPED_SIGNUP_MESSAGE
    if intent == Commitment.MAYBE:
        if existing.status == SignupStatus.TENTATIVE:
            return ALREADY_TENTATIVE_MESSAGE
        return None
    if existing.status not in RETURNABLE_STATUSES:
        return ALREADY_SIGNED_UP_MESSAGE
    return None


def existing_signup_refusal(
    event: Event, user: CustomUser, *, intent: Commitment = Commitment.MAIN
) -> str | None:
    """Read-only: why the user's existing signup on ``event`` refuses a new one."""
    existing = EventSignup.objects.nocache().filter(event=event, user=user).first()
    return refusal_for_existing(existing, intent=intent)


def friend_id_check_applies(
    event: Event, user: CustomUser, intent: Commitment = Commitment.MAIN
) -> bool:
    """Whether a self-serve signup would get past everything but the Friend ID.

    Read-only; NEEDS_APPROVAL reasons never make it False.
    """
    if self_serve_refusal(event) is not None:
        return False
    if existing_signup_refusal(event, user, intent=intent) is not None:
        return False
    return not evaluate_signup(event, user, intent=intent).blocking
