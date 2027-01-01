"""Staff placement (#508): which eligibility rules it overrides, and when it is allowed."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from app.models import CustomUser
from events.constants import Commitment, EventState
from events.eligibility.checks.window import window_reasons
from events.eligibility.context import MembershipFacts
from events.eligibility.evaluate import evaluate_signup
from events.eligibility.membership import membership_facts, requires_membership
from events.eligibility.steam import event_requires_friend_id, stored_not_found_reason
from events.eligibility_contract.reasons import Reason, ReasonCode, Severity
from events.models import Event
from events.signup_windows import accepting_states
from events.signups.overrides import Violation

_STAFF_LABELS: dict[str, str] = {
    ReasonCode.SIGNUP_WINDOW_NOT_OPEN: "Sign-ups not open yet for this member",
    ReasonCode.ACCOUNT_UNKNOWN: "No DraftForge account",
}


def staff_placement_states(event: Event) -> frozenset[str]:
    """States in which staff may place a member: what the close mode accepts,
    plus roll call."""
    return accepting_states(event) | {EventState.ROLL_CALL}


def _staff_message(reason: Reason) -> str:
    code = str(reason.code)
    if code in _STAFF_LABELS:
        return _STAFF_LABELS[code]
    if code in ReasonCode.values:
        return str(ReasonCode(code).label)
    return reason.message


def _violations(reasons: Iterable[Reason]) -> list[Violation]:
    seen: set[str] = set()
    out: list[Violation] = []
    for reason in reasons:
        code = str(reason.code)
        if code in seen:
            continue
        seen.add(code)
        out.append(
            Violation(
                code=code,
                rule=reason.rule,
                message=_staff_message(reason),
                category="eligibility",
                params=dict(reason.params),
            )
        )
    return out


def placement_violations(
    event: Event,
    user: CustomUser,
    *,
    actor: CustomUser | None,
    now: datetime,
    membership: MembershipFacts | None = None,
    include_approval: bool = True,
    include_window: bool = True,
    intent: Commitment = Commitment.MAIN,
) -> list[Violation]:
    """Every eligibility rule a self sign-up by ``user`` would be refused or
    held for right now; staff placement overrides them all. Event state and
    duplicate signups are not eligibility and stay the caller's refusals.

    For a row that already exists, ``include_approval=False`` drops the
    needs-approval reasons and ``include_window=False`` the sign-up window."""
    if membership is None and requires_membership(event):
        membership = membership_facts(event, user, network=False)
    evaluated = evaluate_signup(
        event, user, intent=intent, actor=actor, now=now, membership=membership
    )
    reasons: list[Reason] = list(evaluated.reasons)
    if include_window:
        reasons.extend(window_reasons(event, user, now=now))
    flagged = user.steam_account_id
    if (
        flagged is not None
        and user.steam_account_not_found
        and event_requires_friend_id(event)
    ):
        reasons.append(stored_not_found_reason(flagged))
    if not include_approval:
        reasons = [r for r in reasons if r.severity != Severity.NEEDS_APPROVAL]
    return _violations(reasons)
