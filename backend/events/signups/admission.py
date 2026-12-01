"""Whether members may add themselves to an event (self-serve signups)."""

from app.models import CustomUser
from events.constants import Commitment
from events.eligibility.evaluate import evaluate_signup
from events.eligibility.reasons import EligibilityResult
from events.models import Event
from events.signups.gates import (
    NOT_ACCEPTING_MESSAGE as NOT_ACCEPTING_MESSAGE,
)
from events.signups.gates import (
    SELF_SERVE_DISABLED_MESSAGE as SELF_SERVE_DISABLED_MESSAGE,
)
from events.signups.gates import (
    SupportsAdmission as SupportsAdmission,
)
from events.signups.gates import (
    decline_offered as decline_offered,
)
from events.signups.gates import (
    self_serve_offered as self_serve_offered,
)
from events.signups.gates import (
    self_serve_open_q as self_serve_open_q,
)
from events.signups.gates import (
    self_serve_refusal as self_serve_refusal,
)
from org.standing.cache import StandingCache
from telemetry.logging import get_logger

log = get_logger(__name__)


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
