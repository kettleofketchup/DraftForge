"""Read-only public decisions and the locked decision-to-write boundary."""

from collections.abc import Collection
from dataclasses import dataclass, replace
from datetime import datetime

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from app.models import CustomUser
from events.constants import Commitment, EventState, SignupStatus
from events.eligibility.checks.membership import membership_reasons
from events.eligibility.checks.window import member_opens_at, window_reasons
from events.eligibility.context import MembershipFacts
from events.eligibility.evaluate import evaluate_signup
from events.eligibility.fixes import resolve_result
from events.eligibility.membership import membership_facts, requires_membership
from events.eligibility.steam import (
    FriendIdCheck,
    check_signup_friend_id,
    event_requires_friend_id,
    friend_id_check_needed,
    friend_id_not_found_reason,
    stored_not_found_reason,
)
from events.eligibility_contract.reasons import (
    EligibilityResult,
    FixKind,
    Reason,
    ReasonCode,
    Rule,
    Severity,
)
from events.models import Event, EventSignup, EventTeam
from events.ready_check_constants import DROPPED_SIGNUP_MESSAGE
from events.rosters.maybe import is_maybe_in_line
from events.signup_windows import has_rank_windows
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
from events.signups.on_behalf import (
    actor_reasons,
    for_actor,
    target_profile_reasons,
)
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
        is_maybe_in_line(existing)
        if intent == Commitment.MAYBE
        else not is_maybe_in_line(existing)
        and existing.status not in {SignupStatus.CANCELLED, SignupStatus.REJECTED}
    )
    if not duplicate:
        return None
    message = (
        "Already signed up as a Maybe"
        if intent == Commitment.MAYBE
        else "User has already signed up for this event."
    )
    return Reason(
        ReasonCode.ALREADY_SIGNED_UP, Severity.BLOCK, "existing-signup", message
    )


def _admissible(event: Event, result: EligibilityResult) -> bool:
    return result.admissible and not (
        event.ineligible_signup_handling == "refuse" and result.approval
    )


def _offer_maybe_only_if_admissible(
    event: Event, result: EligibilityResult
) -> EligibilityResult:
    """Keep the Sign up as Maybe fix only when the restriction is the sole
    obstacle, so the offered Maybe is not itself refused."""
    others = EligibilityResult(
        tuple(r for r in result.reasons if r.code != ReasonCode.RSVP_RESTRICTED)
    )
    if len(others.reasons) == len(result.reasons) or _admissible(event, others):
        return result
    return _without_maybe_fix(result)


def _strip_maybe_fix(reason: Reason) -> Reason:
    fixes = tuple(f for f in reason.fixes if f.kind != FixKind.SIGN_UP_MAYBE)
    return replace(reason, fix=fixes[0] if fixes else None, fixes=fixes)


def _without_maybe_fix(result: EligibilityResult) -> EligibilityResult:
    return EligibilityResult(
        tuple(
            _strip_maybe_fix(r) if r.code == ReasonCode.RSVP_RESTRICTED else r
            for r in result.reasons
        )
    )


_HARD_RULES: frozenset[str] = frozenset(
    {Rule.MEMBERSHIP_ONLY, Rule.RSVP_RESTRICTED_BLOCK}
)


def _decision(event: Event, reasons: Collection[Reason]) -> AdmissionDecision:
    seen: set[str] = set()
    unique: list[Reason] = []
    for reason in reasons:
        if reason.code not in seen:
            seen.add(reason.code)
            unique.append(reason)
    result = _offer_maybe_only_if_admissible(
        event, resolve_result(EligibilityResult(tuple(unique)), event)
    )
    return AdmissionDecision(result=result, admissible=_admissible(event, result))


def decide_signup(
    event: Event,
    user: CustomUser,
    *,
    intent: Commitment,
    existing: EventSignup | None,
    discord_role_ids: Collection[str] | None = None,
    standing_cache: StandingCache | None = None,
    membership: MembershipFacts | None = None,
    now: datetime | None = None,
) -> AdmissionDecision:
    """Preview public admission against the caller's supplied snapshot; never write."""
    intent = Commitment(intent)
    now = now or timezone.now()
    evaluated = evaluate_signup(
        event,
        user,
        intent=intent,
        now=now,
        discord_role_ids=discord_role_ids,
        standing_cache=standing_cache,
        membership=membership,
    )
    duplicate = _duplicate_reason(existing, intent)
    # An existing signup is answered by the duplicate reason, never by a
    # restriction whose Maybe fix would downgrade a held seat.
    evaluated_reasons = tuple(
        r
        for r in evaluated.reasons
        if duplicate is None or r.code != ReasonCode.RSVP_RESTRICTED
    )
    opens = (
        member_opens_at(event, user)
        if event.state == EventState.UPCOMING and has_rank_windows(event)
        else None
    )
    # Hard ineligibility outranks timing; a window refusal strips the Maybe fix.
    hard = tuple(r for r in evaluated_reasons if r.rule in _HARD_RULES)
    decision = _decision(
        event,
        (
            *event_gate_reasons(event, opens_at=opens),
            *hard,
            *window_reasons(event, user, now=now),
            *(r for r in evaluated_reasons if r.rule not in _HARD_RULES),
            *((duplicate,) if duplicate else ()),
        ),
    )
    if existing is not None and is_maybe_in_line(existing):
        return AdmissionDecision(
            _without_maybe_fix(decision.result), decision.admissible
        )
    return decision


def decide_before_account(
    event: Event, membership: MembershipFacts | None
) -> AdmissionDecision:
    """Event gates and membership: what is decidable before resolving or
    creating an account or org membership."""
    return _decision(
        event, (*event_gate_reasons(event), *membership_reasons(event, membership))
    )


def _with_target_profile(
    event: Event, decision: AdmissionDecision, target: CustomUser
) -> AdmissionDecision:
    profile = target_profile_reasons(event, target)
    codes = {r.code for r in profile}
    combined = _decision(
        event,
        (*(r for r in decision.result.reasons if r.code not in codes), *profile),
    )
    return AdmissionDecision(for_actor(combined.result), combined.admissible)


def decide_on_behalf(
    event: Event,
    actor: CustomUser,
    target: CustomUser,
    *,
    intent: Commitment,
    existing: EventSignup | None,
    actor_membership: MembershipFacts | None = None,
    membership: MembershipFacts | None = None,
) -> AdmissionDecision:
    """Preview an on-behalf signup: the actor's standing, then the target's
    full admission. Never writes."""
    refused = actor_reasons(event, actor, actor_membership)
    if refused:
        return _decision(event, refused)
    decision = decide_signup(
        event, target, intent=intent, existing=existing, membership=membership
    )
    return _with_target_profile(event, decision, target)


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
    actor_membership: MembershipFacts | None = None,
) -> EventSignup:
    """Admit ``user``; a member actor other than ``user`` signs them up on
    their behalf, which needs the event's on-behalf setting and membership."""
    intent = Commitment(intent)
    on_behalf = actor.signs_up_other(user.pk)
    if membership is None and requires_membership(event):
        membership = membership_facts(event, user, network=False)
    if on_behalf and actor_membership is None and requires_membership(event):
        actor_membership = membership_facts(event, actor.user, network=False)
    locked = lock_event(event)
    if on_behalf:
        refused = actor_reasons(locked, actor.user, actor_membership)
        if refused:
            _refuse(
                _decision(locked, refused), locked, user.pk, intent=intent, actor=actor
            )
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
    flagged_id = fresh_user.steam_account_id
    if (
        flagged_id is not None
        and fresh_user.steam_account_not_found
        and event_requires_friend_id(locked)
    ):
        decision = _decision(
            locked, (*decision.result.reasons, stored_not_found_reason(flagged_id))
        )
    if on_behalf:
        decision = _with_target_profile(locked, decision, fresh_user)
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
        if on_behalf:
            conflict = AdmissionDecision(for_actor(conflict.result), False)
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


def friend_id_check_applies(
    event: Event,
    user: CustomUser,
    intent: Commitment = Commitment.MAIN,
    membership: MembershipFacts | None = None,
) -> bool:
    """Whether a self-serve signup would get past everything but the Friend ID.

    Read-only; NEEDS_APPROVAL reasons never make it False. Without
    membership a members-only event reads cached membership only.
    """
    if membership is None and requires_membership(event):
        membership = membership_facts(event, user, network=False)
    decision = decide_signup(
        event,
        user,
        intent=intent,
        existing=_existing(event, user),
        membership=membership,
    )
    return not decision.result.blocking


def check_friend_id(
    event: Event,
    user: CustomUser,
    fid: str | None,
    *,
    intent: Commitment,
    actor: SignupActor | None = None,
    network: bool = True,
    gated: bool = True,
    not_found_message: str | None = None,
    membership: MembershipFacts | None = None,
) -> FriendIdCheck:
    """The Friend ID step of a self-serve signup, run before ``admit_signup``.

    Steam lookups cannot run under the event lock, so this is the one
    admission step outside it. ``gated`` skips it when the signup would be
    refused for another reason. Raises SignupRefused when Steam has no account
    with the ID (``not_found_message`` formats ``{id}``); other Friend ID
    input errors propagate as ValidationError. Call outside atomic.
    """
    if not friend_id_check_needed(fid, user, event):
        return FriendIdCheck.SKIPPED
    if gated and not friend_id_check_applies(event, user, intent, membership):
        return FriendIdCheck.SKIPPED
    try:
        return check_signup_friend_id(fid, user, event, network=network)
    except ValidationError as exc:
        if exc.code != ReasonCode.STEAM_ACCOUNT_NOT_FOUND or not exc.params:
            raise
        account_id = exc.params["account_id"]
        message = (
            not_found_message.format(id=account_id)
            if not_found_message
            else exc.messages[0]
        )
        decision = _decision(event, (friend_id_not_found_reason(account_id, message),))
        _refuse(decision, event, user.pk, intent=intent, actor=actor)
        raise
