"""Reinstating a removed signup, back to its recorded place when history allows."""

from enum import Enum

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser
from common.cache_utils import invalidate_after_commit
from events import discord as events_discord
from events.constants import Commitment, SignupAction, SignupStatus
from events.eligibility import clear_eligibility, evaluate_signup, stamp_eligibility
from events.eligibility.context import MembershipFacts
from events.eligibility.membership import membership_facts
from events.eligibility_contract.reasons import EligibilityResult
from events.models import Event, EventSignup, ReadyCheck, SignupLedgerEntry
from events.ready_check_constants import DROPPED_SIGNUP_MESSAGE, ReadyCheckEntryState
from events.ready_check_core import enrol_signup_if_live, live_ready_check
from events.roster import _roster_add_if_joins
from events.rosters.maybe import maybe_on_fill_list, place_maybe, restricted_to_maybe
from events.rosters.placement import (
    apply_decision,
    clear_placement,
    decide_placement,
    next_waitlist_position,
    refill_event,
    return_placement,
    sync_placement_from_status,
)
from events.schemas import SignupSnapshot
from events.signup_windows import is_late
from events.signups.admission import NOT_ACCEPTING_MESSAGE, ensure_self_serve
from events.signups.capacity import lock_event, seat_holding_statuses
from events.signups.ledger import SignupActor, latest_restorable_withdrawal
from events.signups.line import (
    forfeits_on_withdraw,
    restamp_to_back,
    restore_place,
    start_first_fields,
)
from events.signups.recording import _ranked_snapshot, _record_leaf, _require_reason
from events.signups.requirements import _decide_signup_status
from events.signups.reread import _reread_signup
from events.signups.void import (
    RESTORE_OVER_CAPACITY_MESSAGE,
    _void_violations,
    void_withdrawal,
)

LATE_REINSTATE_MESSAGE = "Sign up again to join the waitlist."


@transaction.atomic
def reinstate_signup(
    signup: EventSignup,
    *,
    actor: SignupActor,
    for_staff_placement: bool = True,
    reason: str = "",
    membership: MembershipFacts | None = None,
) -> EventSignup:
    """Bring a removed signup back into the active list.

    Behavior depends on event state:
      - signups_open: CANCELLED → the status a new signup would get
                      (``_decide_signup_status``), or WAITLISTED if full.
      - roll_call:    CANCELLED or REJECTED → APPROVED, so the player
                      reappears in the Awaiting Confirmation list and admins
                      can re-confirm without leaving the rollcall screen.
    Either way the row is placed on the roster its gates pick. A Maybe stays a
    Maybe: on the fill list with ``maybe_placement=fill_list``, else tentative.
    DROPPED is reinstated like CANCELLED, by staff only; a DROPPED entry in
    the live ready check becomes EXCUSED.
    Staff reinstate with withdrawal history restores the recorded line place
    when it fits under capacity. While signups are open the status is still
    decided as for a new signup, and the entry is a reinstatement caused by
    the withdrawal; in roll call it delegates to ``void_withdrawal``. Over
    capacity, signups-open falls back to the plain reinstate (waitlisted when
    full) and roll call refuses: only an explicit void may seat over capacity.
    """
    _reread_signup(signup)
    event = signup.event
    if signup.status == SignupStatus.DROPPED and not for_staff_placement:
        raise ValueError(DROPPED_SIGNUP_MESSAGE)
    member_result: EligibilityResult | None = None
    if not for_staff_placement:
        fresh_user = CustomUser.objects.nocache().get(pk=signup.user_id)
        if membership is None:
            membership = membership_facts(event, fresh_user, network=False)
        event = lock_event(event)
        member_result = ensure_self_serve(
            event, fresh_user, actor=actor, membership=membership
        )
        if is_late(event, timezone.now()):
            raise ValueError(LATE_REINSTATE_MESSAGE)
    if event.state == "roll_call":
        if signup.status not in (
            SignupStatus.CANCELLED,
            SignupStatus.REJECTED,
            SignupStatus.DROPPED,
        ):
            raise ValueError(
                "Only removed or rejected signups can be reinstated during roll call."
            )
        delegate = _void_delegation(signup, for_staff_placement=for_staff_placement)
        if delegate == _VoidDelegation.OVER_CAPACITY:
            raise ValueError(RESTORE_OVER_CAPACITY_MESSAGE)
        if delegate == _VoidDelegation.VOID:
            return void_withdrawal(signup, actor=actor, reason=reason)
        reason = _require_reason(
            signup, actor=actor, action=SignupAction.REINSTATED, reason=reason
        )
        before = _ranked_snapshot(signup)
        locked = lock_event(event)
        check = live_ready_check(locked, lock=True)
        was_dropped = signup.status == SignupStatus.DROPPED
        restamp = _reinstate_restamp_reason(
            signup,
            locked,
            for_staff_placement=for_staff_placement,
            waitlisted=False,
        )
        signup.waitlist_position = None
        if signup.commitment == Commitment.MAYBE:
            placed = _place_returning_maybe(signup, locked)
        else:
            signup.status = SignupStatus.APPROVED
            placed = return_placement(signup, locked)
        cleared = clear_eligibility(signup)
        signup.save(
            update_fields=[
                "status",
                "waitlist_position",
                *cleared,
                *placed,
                *_reinstate_restamp(signup, restamp),
                "updated_at",
            ]
        )
        if check is not None and was_dropped:
            check.entries.filter(
                signup_id=signup.pk, state=ReadyCheckEntryState.DROPPED
            ).update(state=ReadyCheckEntryState.EXCUSED)
        _record_reinstated(
            signup, before, event=event, actor=actor, check=check, reason=reason
        )
        enrol_signup_if_live(signup, actor=actor)
        invalidate_after_commit(signup, event)
        transaction.on_commit(lambda: events_discord.notify_signup_changed(event))
        return signup

    if signup.status not in (SignupStatus.CANCELLED, SignupStatus.DROPPED):
        raise ValueError("Only cancelled signups can be reinstated.")
    if event.state != "signups_open":
        raise ValueError(NOT_ACCEPTING_MESSAGE)
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.REINSTATED, reason=reason
    )
    before = _ranked_snapshot(signup)
    locked = lock_event(event) if for_staff_placement else event
    delegate, voided = _restorable(signup, for_staff_placement=for_staff_placement)
    result = (
        evaluate_signup(locked, signup.user, for_staff_placement=True)
        if for_staff_placement
        else member_result
    )
    assert result is not None
    # A member bringing themselves back ends a staff placement; staff keep it.
    placement_fields = ["staff_placed"] if signup.staff_placed else []
    if not for_staff_placement:
        signup.staff_placed = False
    decided = EligibilityResult() if signup.staff_placed else result
    if delegate == _VoidDelegation.VOID and voided is not None:
        return _reinstate_in_place(
            signup,
            voided,
            before,
            locked,
            result=result,
            decided=decided,
            extra_fields=placement_fields,
            actor=actor,
            reason=reason,
        )
    if signup.commitment == Commitment.MAYBE:
        placed = _place_returning_maybe(signup, locked)
    else:
        placed = apply_decision(
            signup,
            decide_placement(locked, signup.user_id),
            seated_status=_decide_signup_status(locked, decided),
            event=locked,
        )
    waitlisted = signup.status == SignupStatus.WAITLISTED
    restamp = _reinstate_restamp_reason(
        signup, locked, for_staff_placement=for_staff_placement, waitlisted=waitlisted
    )
    if not waitlisted:
        _roster_add_if_joins(signup)
    stamped = stamp_eligibility(signup, result)
    signup.save(
        update_fields=[
            *placed,
            *placement_fields,
            *stamped,
            *_reinstate_restamp(signup, restamp),
            "updated_at",
        ]
    )
    _record_reinstated(
        signup,
        before,
        event=locked,
        actor=actor,
        check=None,
        reason=reason,
        caused_by=voided,
    )
    invalidate_after_commit(signup, event)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(event))
    return signup


def _place_returning_maybe(signup: EventSignup, event: Event) -> list[str]:
    """A Maybe comes back a Maybe: on the fill list, or tentative off every list."""
    if maybe_on_fill_list(event):
        placed = place_maybe(signup, event=event)
        signup.placement_locked = restricted_to_maybe(event, signup.user_id)
        return placed
    signup.status = SignupStatus.TENTATIVE
    signup.waitlist_position = None
    return ["status", "waitlist_position", *clear_placement(signup)]


def _reinstate_in_place(
    signup: EventSignup,
    voided: SignupLedgerEntry,
    before: SignupSnapshot,
    event: Event,
    *,
    result: EligibilityResult,
    decided: EligibilityResult,
    extra_fields: list[str],
    actor: SignupActor,
    reason: str,
) -> EventSignup:
    """Back to the recorded line place, admitted as a new signup would be;
    ``decided`` is what the status is decided from (clean for a staff placement)."""
    snap = SignupSnapshot.model_validate(voided.before)
    restore_place(signup, snap)
    if signup.status == SignupStatus.WAITLISTED:
        signup.waitlist_position = next_waitlist_position(event)
    else:
        signup.waitlist_position = None
        if signup.status in seat_holding_statuses(event):
            signup.status = _decide_signup_status(event, decided)
    stamped = stamp_eligibility(signup, result)
    placed = sync_placement_from_status(signup, event)
    signup.save(
        update_fields=[
            "status",
            "waitlist_position",
            *extra_fields,
            *stamped,
            *placed,
            "updated_at",
        ]
    )
    _roster_add_if_joins(signup)
    entry = _record_reinstated(
        signup,
        before,
        event=event,
        actor=actor,
        check=None,
        reason=reason,
        caused_by=voided,
    )
    promoted = refill_event(event, cause=entry)
    if any(p.pk == signup.pk for p in promoted):
        _reread_signup(signup)
    invalidate_after_commit(signup, event)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(event))
    return signup


def _reinstate_restamp_reason(
    signup: EventSignup, event: Event, *, for_staff_placement: bool, waitlisted: bool
) -> str | None:
    """Why a reinstated row goes to the back of the line, or None to keep its place."""
    if signup.first_signed_up_at is None:
        return "bare_decline"
    if not for_staff_placement:
        return "member_reinstate" if forfeits_on_withdraw(event) else None
    return "staff_reinstate" if waitlisted else None


def _reinstate_restamp(signup: EventSignup, reason: str | None) -> list[str]:
    if reason is None:
        return []
    fields = restamp_to_back(signup, reason=reason)
    if signup.first_signed_up_at is None:
        fields += start_first_fields(signup)
    return fields


def _record_reinstated(
    signup: EventSignup,
    before: SignupSnapshot,
    *,
    event: Event,
    actor: SignupActor,
    check: ReadyCheck | None,
    reason: str,
    caused_by: SignupLedgerEntry | None = None,
) -> SignupLedgerEntry:
    return _record_leaf(
        signup,
        event=event,
        actor=actor,
        action=SignupAction.REINSTATED,
        before=before,
        after=_ranked_snapshot(signup),
        reason=reason,
        correlation_id=f"rc{check.pk}:reinstate" if check is not None else "",
        caused_by=caused_by,
    )


class _VoidDelegation(Enum):
    NONE = "none"
    VOID = "void"
    OVER_CAPACITY = "over_capacity"


def _void_delegation(
    signup: EventSignup, *, for_staff_placement: bool
) -> _VoidDelegation:
    return _restorable(signup, for_staff_placement=for_staff_placement)[0]


def _restorable(
    signup: EventSignup, *, for_staff_placement: bool
) -> tuple[_VoidDelegation, SignupLedgerEntry | None]:
    if not for_staff_placement:
        return _VoidDelegation.NONE, None
    locked = lock_event(signup.event)
    voided = latest_restorable_withdrawal(signup)
    if voided is None:
        return _VoidDelegation.NONE, None
    if _void_violations(locked, SignupSnapshot.model_validate(voided.before), signup):
        return _VoidDelegation.OVER_CAPACITY, voided
    return _VoidDelegation.VOID, voided
