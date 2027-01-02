"""Transfer an existing signup place or swap two held places atomically."""

import sys
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import uuid4

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser
from common.cache_utils import invalidate_after_commit
from events.constants import (
    ActorRole,
    Commitment,
    EventState,
    SignupAction,
    SignupStatus,
)
from events.discord import notify_mark_interested, notify_signup_changed
from events.eligibility import evaluate_signup
from events.eligibility.context import MembershipFacts
from events.eligibility.membership import membership_facts
from events.eligibility_contract.reasons import EligibilityResult, ReasonCode, Severity
from events.exceptions import SpotTransferRefused
from events.models import Event, EventRosterSeat, EventSignup, ReadyCheck
from events.ready_check_constants import (
    REMOVED_SIGNUP_STATUSES,
    ReadyCheckEntryState,
    ReadyCheckPhase,
)
from events.ready_check_core import (
    check_scope,
    enrol_signup_if_live,
    live_ready_check,
    scope_statuses,
)
from events.roster import _roster_add_if_joins, _roster_remove_if_left
from events.rosters.maybe import is_maybe_in_line
from events.rosters.placement import PLACEMENT_FIELDS, clear_placement
from events.schemas import SignupSnapshot
from events.signups.capacity import lock_event, seat_holding_statuses
from events.signups.ledger import (
    SignupActor,
    record_signup_change,
    require_staff_reason,
    snapshot,
)
from events.signups.line import (
    restamp_to_back,
    same_gate_distance,
    swap_places,
    waitlist_rank,
)
from events.signups.overrides import (
    OverrideRequired,
    Violation,
    check_overrides,
    org_override_settings,
)
from events.signups.recording import _ranked_snapshot
from events.signups.requirements import _decide_signup_status
from events.signups.void import _STAFF_SEATED_STATUSES, _restored_eligibility
from org.membership import resolve_or_create_org_user
from org.models import OrgUser
from telemetry.logging import get_logger

log = get_logger(__name__)


TRANSFER_EVENT_STATES: frozenset[str] = frozenset(
    {EventState.SIGNUPS_OPEN, EventState.ROLL_CALL}
)


@dataclass(frozen=True)
class SpotTransferResult:
    mode: Literal["transfer", "swap"]
    giver: EventSignup
    recipient: EventSignup
    correlation_id: str


_PLACE_CLASS: dict[str, int] = {
    SignupStatus.APPROVED: 0,
    SignupStatus.CONFIRMED: 0,
    SignupStatus.RSVP: 1,
    SignupStatus.PENDING_APPROVAL: 1,
    SignupStatus.WAITLISTED: 2,
    SignupStatus.TENTATIVE: 3,
}
_UNPLACED_CLASS = 4
_UNSEQUENCED = sys.maxsize
_SEAT_STATUS_ORDER: tuple[str, ...] = (
    SignupStatus.RSVP,
    SignupStatus.PENDING_APPROVAL,
    SignupStatus.APPROVED,
    SignupStatus.CONFIRMED,
)
_MEMBER_OPAQUE_REASON_CODES: frozenset[str] = frozenset(
    {ReasonCode.CONDUCT_BELOW_THRESHOLD, ReasonCode.RSVP_RESTRICTED}
)
_MEMBER_GENERIC_REASON: dict[str, Any] = {
    "code": "recipient_ineligible",
    "severity": str(Severity.BLOCK),
    "rule": "eligibility",
    "message": "Not eligible for this event",
    "fix": None,
    "fixes": [],
    "params": {},
}
# The giver sees the recipient's reasons: drop params that describe the
# recipient's own profile (their MMR, their rank type).
_MEMBER_PRIVATE_PARAMS: frozenset[str] = frozenset({"mmr", "rank_status"})


def _place_rank(signup: EventSignup) -> tuple[int, int, int]:
    return (
        _PLACE_CLASS.get(signup.status, _UNPLACED_CLASS),
        _UNSEQUENCED if signup.line_seq is None else signup.line_seq,
        signup.pk,
    )


def _member_status_cap(giver_status: str, decided: str) -> str:
    if giver_status not in _SEAT_STATUS_ORDER or decided not in _SEAT_STATUS_ORDER:
        return giver_status
    return min(giver_status, decided, key=_SEAT_STATUS_ORDER.index)


def _seat_status_above(status: str, other: str) -> bool:
    if status not in _SEAT_STATUS_ORDER or other not in _SEAT_STATUS_ORDER:
        return False
    return _SEAT_STATUS_ORDER.index(status) > _SEAT_STATUS_ORDER.index(other)


def _member_safe_reasons(
    result: EligibilityResult, *, opaque: bool = False
) -> list[dict[str, Any]]:
    """Reasons a member may see about someone else. Opaque reasons (conduct,
    and non-membership via ``opaque``) collapse into one trailing generic
    entry, so neither can be told apart from the other."""
    out: list[dict[str, Any]] = []
    for reason in result.reasons:
        if reason.code in _MEMBER_OPAQUE_REASON_CODES:
            opaque = True
            continue
        entry = reason.as_dict()
        entry["params"] = {
            k: v for k, v in entry["params"].items() if k not in _MEMBER_PRIVATE_PARAMS
        }
        if entry not in out:
            out.append(entry)
    if opaque:
        out.append(dict(_MEMBER_GENERIC_REASON, params={}))
    return out


_STAFF_REMOVED_STATUSES: frozenset[str] = frozenset(
    {SignupStatus.REJECTED, SignupStatus.DROPPED}
)
_PROBE_REFUSAL_CODES: frozenset[str] = frozenset(
    {"recipient_ineligible", "not_org_member"}
)
TRANSFER_REFUSAL_MESSAGES: dict[str, str] = {
    "transfer_disabled": "Spot transfer is not enabled for this event.",
    "user_signups_disabled": (
        "Self sign-ups are disabled for this event; ask an organizer to move places."
    ),
    "event_state": (
        "Places can only be transferred while signups are open or during roll call."
    ),
    "ready_check_held": "The ready check is paused; resume it to transfer places.",
    "giver_not_active": "This signup no longer holds a place.",
    "same_user": "A place can't be transferred to the member who holds it.",
    "recipient_not_found": "That member could not be found.",
    "recipient_removed": "Staff removed that member from this event.",
    "commitment_mismatch": "Main and Maybe places can't be swapped.",
    "swap_would_demote_recipient": (
        "You can only swap with someone whose place is behind yours"
    ),
    "gate_distance": "That place is too far from this one to transfer.",
    "not_org_member": "That member is not part of this organization.",
    "recipient_ineligible": "That member is not eligible for this event.",
    "special_seat": "Staff granted this seat, so it can't be transferred.",
}


def _refuse_transfer(
    code: str,
    *,
    event: Event,
    actor: SignupActor,
    recipient_user: CustomUser,
    reasons: Sequence[dict[str, Any]] = (),
    shown_code: str | None = None,
) -> SpotTransferRefused:
    emit = log.warning if code in _PROBE_REFUSAL_CODES else log.info
    emit(
        "signup_spot_transfer_refused",
        system="events",
        subsystem="line",
        event_id=event.pk,
        code=code,
        caller_user_id=actor.user.pk if actor.user is not None else None,
        recipient_user_id=recipient_user.pk,
    )
    shown_code = shown_code or code
    return SpotTransferRefused(
        shown_code, TRANSFER_REFUSAL_MESSAGES[shown_code], reasons
    )


def _lock_transfer_rows(
    locked: Event, giver: EventSignup, recipient_user: CustomUser
) -> tuple[EventSignup | None, EventSignup | None]:
    held_pk = (
        EventSignup.objects.nocache()
        .filter(event=locked, user=recipient_user)
        .values_list("pk", flat=True)
        .first()
    )
    pks = {giver.pk} if held_pk is None else {giver.pk, held_pk}
    rows = {
        row.pk: row
        for row in EventSignup.objects.select_for_update()
        .nocache()
        .select_related("user__base_profile")
        .filter(pk__in=pks)
        .order_by("pk")
    }
    for row in rows.values():
        row.event = locked
    return rows.get(giver.pk), None if held_pk is None else rows.get(held_pk)


def _transfer_guard(
    event: Event,
    giver: EventSignup,
    target: EventSignup,
    recipient_user: CustomUser,
    *,
    check: ReadyCheck | None,
    is_staff: bool,
    swap: bool,
) -> str | None:
    if not event.allow_spot_transfer:
        return "transfer_disabled"
    if event.state not in TRANSFER_EVENT_STATES:
        return "event_state"
    if not is_staff and not event.allow_user_signups:
        return "user_signups_disabled"
    if check is not None and check.phase == ReadyCheckPhase.HELD:
        return "ready_check_held"
    if giver.status in REMOVED_SIGNUP_STATUSES:
        return "giver_not_active"
    if giver.user_id == recipient_user.pk:
        return "same_user"
    if not is_staff and target.status in _STAFF_REMOVED_STATUSES:
        return "recipient_removed"
    if swap and is_maybe_in_line(giver) != is_maybe_in_line(target):
        return "commitment_mismatch"
    if (
        swap
        and not is_staff
        and (
            _place_rank(giver) >= _place_rank(target)
            or _seat_status_above(target.status, giver.status)
        )
    ):
        return "swap_would_demote_recipient"
    if not same_gate_distance(giver, target):
        return "gate_distance"
    return None


def _in_special_seat(giver: EventSignup, target: EventSignup) -> bool:
    pks = [row.pk for row in (giver, target) if row.pk is not None]
    return EventRosterSeat.objects.nocache().filter(signup_id__in=pks).exists()


def _is_org_member(event: Event, user: CustomUser) -> bool:
    return (
        event.organization_id is None
        or OrgUser.objects.nocache()
        .active()
        .filter(user=user, organization_id=event.organization_id)
        .exists()
    )


def _member_recipient_eligibility(
    event: Event,
    giver: EventSignup,
    recipient_user: CustomUser,
    actor: SignupActor,
    membership: MembershipFacts | None,
) -> EligibilityResult:
    is_member = _is_org_member(event, recipient_user)
    result = evaluate_signup(
        event,
        recipient_user,
        intent=giver.commitment,
        actor=actor.user,
        membership=membership,
    )
    if not is_member or not result.clean:
        raise _refuse_transfer(
            "recipient_ineligible" if is_member else "not_org_member",
            event=event,
            actor=actor,
            recipient_user=recipient_user,
            reasons=_member_safe_reasons(result, opaque=not is_member),
            shown_code="recipient_ineligible",
        )
    return result


def _require_transfer_reason(
    event: Event,
    giver: EventSignup,
    target: EventSignup,
    *,
    actor: SignupActor,
    actions: tuple[SignupAction, SignupAction],
    reason: str,
) -> str:
    sides = (
        (giver.user_id, actions[0], giver.status),
        (target.user_id, actions[1], target.status if target.pk is not None else None),
    )
    for subject_id, action, from_status in sides:
        reason = require_staff_reason(
            event_id=event.pk,
            policy=event.staff_reason_policy,
            actor=actor,
            subject_id=subject_id,
            action=action,
            from_status=from_status,
            reason=reason,
        )
    return reason


def _gains_seat_status(status: str, held: str) -> bool:
    return status in _SEAT_STATUS_ORDER and (
        held not in _SEAT_STATUS_ORDER or _seat_status_above(status, held)
    )


def _eligibility_violations(
    result: EligibilityResult, *, prefix: str = ""
) -> list[Violation]:
    return [
        Violation(
            code=str(r.code),
            rule=r.rule,
            message=f"{prefix}{r.message}",
            category="eligibility",
            params=dict(r.params),
        )
        for r in result.reasons
    ]


def _violation_codes(violations: Sequence[Violation]) -> list[str]:
    return list(dict.fromkeys(v.code for v in violations))


def _staff_transfer_overrides(
    event: Event,
    giver: EventSignup,
    recipient_user: CustomUser,
    *,
    giver_status: str | None,
    actor: SignupActor,
    acknowledged: Collection[str],
    reason: str,
) -> tuple[list[str], list[str]]:
    is_member = _is_org_member(event, recipient_user)
    recipient_violations = (
        []
        if is_member
        else [
            Violation(
                code="not_org_member",
                rule="membership",
                category="eligibility",
                message="Not a member of this organization",
            )
        ]
    )
    recipient_violations += _eligibility_violations(
        evaluate_signup(
            event,
            recipient_user,
            intent=giver.commitment,
            actor=actor.user,
            for_staff_placement=True,
        )
    )
    giver_violations = (
        _eligibility_violations(
            evaluate_signup(
                event,
                giver.user,
                intent=giver.commitment,
                actor=actor.user,
                for_staff_placement=True,
            ),
            prefix="Giver: ",
        )
        if giver_status is not None and _gains_seat_status(giver_status, giver.status)
        else []
    )
    try:
        check_overrides(
            recipient_violations + giver_violations,
            org_settings=org_override_settings(event.organization_id),
            acknowledged=acknowledged,
            reason=reason,
        )
    except OverrideRequired as exc:
        log.info(
            "spot_transfer_override_required",
            system="events",
            subsystem="line",
            event_id=event.pk,
            giver_signup_id=giver.pk,
            recipient_user_id=recipient_user.pk,
            codes=[v.code for v in exc.violations],
            blocked=exc.blocked,
        )
        raise
    if not is_member:
        resolve_or_create_org_user(recipient_user, event.organization)
    return _violation_codes(giver_violations), _violation_codes(recipient_violations)


def _hand_over_place(
    event: Event, giver: EventSignup, target: EventSignup, status: str
) -> None:
    target.status = status
    target.line_seq = giver.line_seq
    target.signed_up_at = giver.signed_up_at
    target.waitlist_position = giver.waitlist_position
    target.commitment = (
        Commitment.MAYBE
        if status == SignupStatus.TENTATIVE or giver.commitment == Commitment.MAYBE
        else Commitment.MAIN
    )
    for name in PLACEMENT_FIELDS:
        setattr(target, name, getattr(giver, name))
    eligibility = _restored_eligibility(target, event)
    if target.pk is None:
        target.first_signed_up_at = timezone.now()
        target.save()
    else:
        target.save(
            update_fields=[
                "status",
                "line_seq",
                "signed_up_at",
                "waitlist_position",
                "commitment",
                *PLACEMENT_FIELDS,
                *eligibility,
                "updated_at",
            ]
        )
    giver.status = SignupStatus.CANCELLED
    giver.waitlist_position = None
    restamped = restamp_to_back(giver, reason="transferred_out")
    cleared = clear_placement(giver)
    giver.save(
        update_fields=[
            "status",
            "waitlist_position",
            *restamped,
            *cleared,
            "updated_at",
        ]
    )


def _swap_held_places(
    event: Event,
    giver: EventSignup,
    target: EventSignup,
    *,
    giver_status: str,
    target_status: str,
) -> None:
    swap_places(giver, target)
    giver.waitlist_position, target.waitlist_position = (
        target.waitlist_position,
        giver.waitlist_position,
    )
    giver.status, target.status = giver_status, target_status
    if giver_status != target_status:
        for name in PLACEMENT_FIELDS:
            given, taken = getattr(giver, name), getattr(target, name)
            setattr(giver, name, taken)
            setattr(target, name, given)
    for row in (giver, target):
        eligibility = _restored_eligibility(row, event)
        row.save(
            update_fields=[
                "status",
                "waitlist_position",
                *PLACEMENT_FIELDS,
                *eligibility,
                "updated_at",
            ]
        )


_ROLL_CALL_SEATED: frozenset[str] = frozenset(
    {SignupStatus.APPROVED, SignupStatus.CONFIRMED}
)


def _roll_call_seat_status(
    check: ReadyCheck | None, row: EventSignup, status: str
) -> str:
    if check is None or status not in _ROLL_CALL_SEATED:
        return status
    confirmed = (
        row.pk is not None and row.status == SignupStatus.CONFIRMED
    ) or check.entries.filter(
        user_id=row.user_id, state=ReadyCheckEntryState.CONFIRMED
    ).exists()
    return SignupStatus.CONFIRMED if confirmed else SignupStatus.APPROVED


def _counterparty_snapshot(signup: EventSignup, counterparty_id: int) -> SignupSnapshot:
    return snapshot(
        signup,
        extra={"counterparty_user_id": counterparty_id},
        waitlist_rank=waitlist_rank(signup),
    )


@transaction.atomic
def transfer_spot(
    giver: EventSignup,
    recipient_user: CustomUser,
    *,
    actor: SignupActor,
    reason: str = "",
    acknowledged: Collection[str] = (),
    recipient_membership: MembershipFacts | None = None,
) -> SpotTransferResult:
    """Hand the giver's exact place in line to another member, or swap
    places when the recipient already holds one. Nobody else moves."""
    if recipient_membership is None:
        recipient_membership = membership_facts(
            giver.event, recipient_user, network=False
        )
    locked = lock_event(giver.event)
    found, held = _lock_transfer_rows(locked, giver, recipient_user)
    if found is None:
        raise _refuse_transfer(
            "giver_not_active", event=locked, actor=actor, recipient_user=recipient_user
        )
    giver = found
    is_staff = actor.role == ActorRole.STAFF
    swap = held is not None and held.status not in REMOVED_SIGNUP_STATUSES
    target = (
        held if held is not None else EventSignup(event=locked, user=recipient_user)
    )
    check = (
        live_ready_check(locked, lock=True)
        if locked.state == EventState.ROLL_CALL
        else None
    )
    code = _transfer_guard(
        locked,
        giver,
        target,
        recipient_user,
        check=check,
        is_staff=is_staff,
        swap=swap,
    )
    if code is None and _in_special_seat(giver, target):
        code = "special_seat"
    if code is not None:
        raise _refuse_transfer(
            code, event=locked, actor=actor, recipient_user=recipient_user
        )

    mode: Literal["transfer", "swap"] = "swap" if swap else "transfer"
    giver_action, target_action = (
        (SignupAction.SWAPPED, SignupAction.SWAPPED)
        if swap
        else (SignupAction.TRANSFERRED_OUT, SignupAction.TRANSFERRED_IN)
    )
    reason = _require_transfer_reason(
        locked,
        giver,
        target,
        actor=actor,
        actions=(giver_action, target_action),
        reason=reason,
    )
    giver_overridden: list[str] = []
    target_overridden: list[str] = []
    if is_staff:
        giver_overridden, target_overridden = _staff_transfer_overrides(
            locked,
            giver,
            recipient_user,
            giver_status=target.status if swap else None,
            actor=actor,
            acknowledged=acknowledged,
            reason=reason,
        )
        status = giver.status
    else:
        result = _member_recipient_eligibility(
            locked, giver, recipient_user, actor, recipient_membership
        )
        status = _member_status_cap(giver.status, _decide_signup_status(locked, result))
        if swap and _seat_status_above(target.status, status):
            status = target.status
    giver_status = _roll_call_seat_status(check, giver, target.status)
    status = _roll_call_seat_status(check, target, status)
    correlation_id = f"xfer:{uuid4().hex}"

    giver_before = _ranked_snapshot(giver)
    target_before = _ranked_snapshot(target) if target.pk is not None else None
    was_seated = {
        row.pk: row.status in _STAFF_SEATED_STATUSES
        for row in (giver, target)
        if row.pk is not None
    }
    if swap:
        _swap_held_places(
            locked, giver, target, giver_status=giver_status, target_status=status
        )
    else:
        _hand_over_place(locked, giver, target, status)
    for row in (giver, target):
        _roster_add_if_joins(row)
        _roster_remove_if_left(row)

    record_signup_change(
        event=locked,
        subject=giver.user,
        actor=actor,
        action=giver_action,
        signup=giver,
        before=giver_before,
        after=_counterparty_snapshot(giver, recipient_user.pk),
        reason=reason,
        rules_overridden=giver_overridden,
        correlation_id=correlation_id,
    )
    record_signup_change(
        event=locked,
        subject=recipient_user,
        actor=actor,
        action=target_action,
        signup=target,
        before=target_before,
        after=_counterparty_snapshot(target, giver.user_id),
        reason=reason,
        rules_overridden=target_overridden,
        correlation_id=correlation_id,
    )
    if check is not None:
        in_scope = scope_statuses(check_scope(check))
        seated = seat_holding_statuses(locked)
        for row in (giver, target):
            if row.status in seated:
                check.entries.filter(
                    signup_id=row.pk, state=ReadyCheckEntryState.DROPPED
                ).update(state=ReadyCheckEntryState.EXCUSED)
            if row.status in in_scope:
                enrol_signup_if_live(row, actor=actor)

    invalidate_after_commit(giver, target, locked)
    transaction.on_commit(lambda: notify_signup_changed(locked))
    for row in (giver, target):
        if row.status in _STAFF_SEATED_STATUSES and not was_seated.get(row.pk, False):
            user_pk = row.user_id
            transaction.on_commit(
                lambda user_pk=user_pk: notify_mark_interested(locked, user_pk)
            )
    context: dict[str, Any] = {
        "system": "events",
        "subsystem": "line",
        "event_id": locked.pk,
        "mode": mode,
        "giver_signup_id": giver.pk,
        "recipient_signup_id": target.pk,
        "correlation_id": correlation_id,
        "actor_role": str(actor.role),
    }
    transaction.on_commit(lambda: log.info("signup_spot_transferred", **context))
    return SpotTransferResult(
        mode=mode, giver=giver, recipient=target, correlation_id=correlation_id
    )
