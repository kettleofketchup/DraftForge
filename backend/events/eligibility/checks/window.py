"""Sign-up windows by rank and the configurable sign-up close.

Merged by ``events.signups.admission.decide_signup`` only: stored unmet codes,
waitlist promotion and staff placement never see a window.
"""

from __future__ import annotations

from datetime import datetime

from app.models import CustomUser
from events.constants import EventState, SignupRank
from events.eligibility.context import load_org_user
from events.eligibility.ranks import member_ranks
from events.eligibility_contract.reasons import Reason, ReasonCode, Rule, Severity
from events.models import Event
from events.signup_windows import (
    accepting_states,
    closes_at,
    has_rank_windows,
    opens_at,
    rank_lead_minutes,
)

NOT_OPEN_MESSAGE = "Sign-ups are not open for you yet."
CLOSED_MESSAGE = "Sign-ups for this event have closed."

_RANK_RULES: dict[SignupRank, str] = {
    SignupRank.STAFF: Rule.STAFF_WINDOW,
    SignupRank.CONTRIBUTOR: Rule.CONTRIBUTOR_WINDOW,
    SignupRank.NORMAL: Rule.NORMAL_WINDOW,
}


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _ranks(event: Event, user: CustomUser) -> frozenset[SignupRank]:
    if user.pk is None or not user.is_authenticated:
        return frozenset({SignupRank.NORMAL})
    return member_ranks(event, user, load_org_user(event, user))


def _best_rank(event: Event, ranks: frozenset[SignupRank]) -> SignupRank:
    return max(
        ranks,
        key=lambda rank: (rank_lead_minutes(event, rank), rank != SignupRank.NORMAL),
    )


def member_opens_at(event: Event, user: CustomUser) -> datetime | None:
    """When ``user``'s own window opens; None when only the state opens sign-ups."""
    if event.signups_open_at is None or not has_rank_windows(event):
        return event.signups_open_at
    return opens_at(event, _ranks(event, user))


def window_reasons(
    event: Event, user: CustomUser, *, now: datetime
) -> tuple[Reason, ...]:
    """Refusals while the event state accepts sign-ups but the clock does not."""
    if event.state not in accepting_states(event):
        return ()
    reasons: list[Reason] = []
    if (
        event.state == EventState.SIGNUPS_OPEN
        and event.signups_open_at is not None
        and has_rank_windows(event)
    ):
        ranks = _ranks(event, user)
        at = opens_at(event, ranks)
        if at is not None and now < at:
            reasons.append(
                Reason(
                    code=ReasonCode.SIGNUP_WINDOW_NOT_OPEN,
                    severity=Severity.BLOCK,
                    rule=_RANK_RULES[_best_rank(event, ranks)],
                    message=NOT_OPEN_MESSAGE,
                    params={"available_at": _iso(at)},
                )
            )
    closed = closes_at(event)
    if closed is not None and now >= closed:
        reasons.append(
            Reason(
                code=ReasonCode.SIGNUP_WINDOW_CLOSED,
                severity=Severity.BLOCK,
                rule=Rule.SIGNUP_CLOSES,
                message=CLOSED_MESSAGE,
                params={"closed_at": _iso(closed)},
            )
        )
    return tuple(reasons)
