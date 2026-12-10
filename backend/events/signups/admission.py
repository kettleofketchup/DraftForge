"""Read-only public decisions and the locked decision-to-write boundary."""

from collections.abc import Collection
from dataclasses import dataclass

from django.db import IntegrityError, transaction

from app.models import CustomUser
from events.constants import Commitment, SignupStatus
from events.eligibility.checks.membership import membership_reasons
from events.eligibility.context import MembershipFacts
from events.eligibility.evaluate import evaluate_signup
from events.eligibility.fixes import resolve_result
from events.eligibility.membership import membership_facts, requires_membership
from events.eligibility_contract.reasons import (
    EligibilityResult,
    Reason,
    ReasonCode,
    Severity,
)
from events.models import Event, EventSignup, EventTeam
from events.ready_check_constants import DROPPED_SIGNUP_MESSAGE
from events.signups.capacity import lock_event
from events.signups.creation import create_main_signup, create_maybe_signup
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
from events.signups.gates import event_gate_reasons, log_signup_refused
from events.signups.gates import (
    self_serve_offered as self_serve_offered,
)
from events.signups.gates import (
    self_serve_open_q as self_serve_open_q,
)
from events.signups.gates import (
    self_serve_refusal as self_serve_refusal,
)
from events.signups.ledger import SignupActor
from org.standing.cache import StandingCache


class SignupRefused(ValueError):
    """A public signup attempt refused without writing signup state."""

    def __init__(self, message: str, result: EligibilityResult) -> None:
        super().__init__(message)
        self.result = result


@dataclass(frozen=True, slots=True)
class AdmissionDecision:
    result: EligibilityResult
    admissible: bool


def _duplicate_reason(
    existing: EventSignup | None, intent: Commitment
) -> Reason | None:
    if existing is None:
        return None
    if existing.status == SignupStatus.DROPPED:
        return Reason(
            ReasonCode.SIGNUP_DROPPED,
            Severity.BLOCK,
            "signup-dropped",
            DROPPED_SIGNUP_MESSAGE,
        )
    duplicate = (
        existing.status == SignupStatus.TENTATIVE
        if intent == Commitment.MAYBE
        else existing.status
        not in {SignupStatus.TENTATIVE, SignupStatus.CANCELLED, SignupStatus.REJECTED}
    )
    if not duplicate:
        return None
    message = (
        "Already marked as tentative"
        if intent == Commitment.MAYBE
        else "User has already signed up for this event."
    )
    return Reason(
        ReasonCode.ALREADY_SIGNED_UP, Severity.BLOCK, "existing-signup", message
    )


def _decision(event: Event, reasons: Collection[Reason]) -> AdmissionDecision:
    seen: set[str] = set()
    unique: list[Reason] = []
    for reason in reasons:
        if reason.code not in seen:
            seen.add(reason.code)
            unique.append(reason)
    result = resolve_result(EligibilityResult(tuple(unique)), event)
    return AdmissionDecision(
        result=result,
        admissible=result.admissible
        and not (event.ineligible_signup_handling == "refuse" and result.approval),
    )


def decide_signup(
    event: Event,
    user: CustomUser,
    *,
    intent: Commitment,
    existing: EventSignup | None,
    discord_role_ids: Collection[str] | None = None,
    standing_cache: StandingCache | None = None,
    membership: MembershipFacts | None = None,
) -> AdmissionDecision:
    """Preview public admission against the caller's supplied snapshot; never write."""
    intent = Commitment(intent)
    evaluated = evaluate_signup(
        event,
        user,
        intent=intent,
        discord_role_ids=discord_role_ids,
        standing_cache=standing_cache,
        membership=membership,
    )
    duplicate = _duplicate_reason(existing, intent)
    return _decision(
        event,
        (
            *event_gate_reasons(event),
            *evaluated.reasons,
            *((duplicate,) if duplicate else ()),
        ),
    )


def decide_before_account(
    event: Event, membership: MembershipFacts | None
) -> AdmissionDecision:
    """Event gates and membership: what is decidable before resolving or
    creating an account or org membership."""
    return _decision(
        event, (*event_gate_reasons(event), *membership_reasons(event, membership))
    )


def _refuse(
    decision: AdmissionDecision,
    event: Event,
    user_id: int | None,
    *,
    intent: Commitment,
    actor: SignupActor | None = None,
) -> None:
    if decision.admissible:
        return
    result = decision.result
    log_signup_refused(
        event,
        result,
        user_id=user_id,
        intent=intent,
        means=actor.means if actor else "",
        correlation_id=actor.correlation_id if actor else "",
    )
    primary = result.blocking[0] if result.blocking else result.approval[0]
    raise SignupRefused(primary.message, result)


def _existing(event: Event, user: CustomUser) -> EventSignup | None:
    return (
        EventSignup.objects.nocache()
        .select_related("user__base_profile")
        .filter(event=event, user=user)
        .first()
    )


def _signup_uniqueness_conflict(error: IntegrityError) -> bool:
    cause = error.__cause__
    constraint = getattr(getattr(cause, "diag", None), "constraint_name", None)
    if constraint is not None:
        return constraint == "unique_event_user_signup"
    return (
        str(error)
        == "UNIQUE constraint failed: events_eventsignup.event_id, events_eventsignup.user_id"
    )


@transaction.atomic
def admit_signup(
    event: Event,
    user: CustomUser,
    *,
    intent: Commitment,
    actor: SignupActor,
    discord_role_ids: Collection[str] | None = None,
    event_team: EventTeam | None = None,
    membership: MembershipFacts | None = None,
) -> EventSignup:
    intent = Commitment(intent)
    if membership is None and requires_membership(event):
        membership = membership_facts(event, user, network=False)
    locked = lock_event(event)
    fresh_user = (
        CustomUser.objects.nocache().select_related("base_profile").get(pk=user.pk)
    )
    existing = _existing(locked, fresh_user)
    decision = decide_signup(
        locked,
        fresh_user,
        intent=intent,
        existing=existing,
        discord_role_ids=discord_role_ids,
        membership=membership,
    )
    _refuse(decision, locked, fresh_user.pk, intent=intent, actor=actor)
    try:
        with transaction.atomic():
            if intent == Commitment.MAYBE:
                return create_maybe_signup(
                    locked, fresh_user, existing=existing, actor=actor
                )
            return create_main_signup(
                locked,
                fresh_user,
                existing=existing,
                result=decision.result,
                actor=actor,
                event_team=event_team,
            )
    except IntegrityError as error:
        if existing is not None or not _signup_uniqueness_conflict(error):
            raise
        duplicate = _duplicate_reason(_existing(locked, fresh_user), intent)
        if duplicate is None:
            raise
        conflict = _decision(locked, (*decision.result.reasons, duplicate))
        _refuse(conflict, locked, fresh_user.pk, intent=intent, actor=actor)
        raise


def ensure_self_serve(
    event: Event,
    user: CustomUser,
    *,
    intent: Commitment = Commitment.MAIN,
    standing_cache: StandingCache | None = None,
    actor: SignupActor | None = None,
    membership: MembershipFacts | None = None,
) -> EligibilityResult:
    """Compatibility gate for restores/rechecks, without public duplicate policy."""
    decision = decide_signup(
        event,
        user,
        intent=intent,
        existing=None,
        standing_cache=standing_cache,
        membership=membership,
    )
    _refuse(decision, event, user.pk, intent=intent, actor=actor)
    return decision.result
