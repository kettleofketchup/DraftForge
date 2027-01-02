"""Staff void of a withdrawal: restore a removed signup to its recorded place."""

from collections.abc import Collection
from typing import Any

from django.db import transaction

from common.cache_utils import invalidate_after_commit
from events import discord as events_discord
from events.constants import EventState, SignupAction, SignupStatus
from events.eligibility import clear_eligibility, evaluate_signup, stamp_eligibility
from events.models import Event, EventSignup, SignupLedgerEntry
from events.ready_check_constants import ReadyCheckEntryState
from events.ready_check_core import enrol_signup_if_live, live_ready_check
from events.roster import _roster_add_if_joins
from events.rosters.placement import (
    has_returning_seat_for,
    next_waitlist_position,
    refill_event,
    sync_placement_from_status,
)
from events.schemas import SignupSnapshot
from events.signups.admission import NOT_ACCEPTING_MESSAGE
from events.signups.capacity import (
    count_seats,
    lock_event,
    seat_holding_statuses,
)
from events.signups.ledger import SignupActor, latest_restorable_withdrawal, snapshot
from events.signups.line import restore_place, waitlist_rank
from events.signups.overrides import (
    OverrideRequired,
    Violation,
    check_overrides,
    org_override_settings,
)
from events.signups.recording import _ranked_snapshot, _record_leaf, _require_reason
from events.signups.reread import _reread_signup
from telemetry.logging import get_logger

logger = get_logger(__name__)


VOID_NOT_REMOVED_MESSAGE = "Only withdrawn or rejected signups can be voided."

VOID_NO_HISTORY_MESSAGE = "This withdrawal has no recorded place to restore."

VOIDABLE_STATUSES: frozenset[str] = frozenset(
    {SignupStatus.CANCELLED, SignupStatus.REJECTED}
)

VOIDABLE_EVENT_STATES: frozenset[str] = frozenset(
    {EventState.SIGNUPS_OPEN, EventState.ROLL_CALL}
)

VOID_OVER_CAPACITY_MESSAGE = (
    "Event is at capacity; restoring seats this member over capacity."
)

RESTORE_OVER_CAPACITY_MESSAGE = (
    "Event is at capacity; use Void withdrawal to restore this member over capacity."
)

_STAFF_SEATED_STATUSES: frozenset[str] = frozenset(
    {SignupStatus.APPROVED, SignupStatus.CONFIRMED}
)


def _over_capacity_violation(event: Event) -> Violation:
    return Violation(
        code="over_capacity",
        rule="capacity",
        category="seating",
        message=VOID_OVER_CAPACITY_MESSAGE,
        params={"capacity": event.max_players, "seated": count_seats(event)},
    )


def _void_violations(
    event: Event, snap: SignupSnapshot, signup: EventSignup
) -> list[Violation]:
    if snap.status in seat_holding_statuses(event) and not has_returning_seat_for(
        event, signup
    ):
        return [_over_capacity_violation(event)]
    return []


def _check_void_overrides(
    signup: EventSignup,
    event: Event,
    snap: SignupSnapshot,
    *,
    acknowledged_codes: Collection[str],
    reason: str,
) -> list[str]:
    try:
        return check_overrides(
            _void_violations(event, snap, signup),
            org_settings=org_override_settings(event.organization_id),
            acknowledged=acknowledged_codes,
            reason=reason,
        )
    except OverrideRequired as exc:
        logger.info(
            "void_override_required",
            system="events",
            subsystem="void",
            signup_id=signup.pk,
            event_id=event.pk,
            codes=[v.code for v in exc.violations],
            blocked=exc.blocked,
        )
        raise


def _restored_eligibility(signup: EventSignup, event: Event) -> list[str]:
    if signup.status in _STAFF_SEATED_STATUSES:
        return clear_eligibility(signup)
    return stamp_eligibility(
        signup, evaluate_signup(event, signup.user, for_staff_placement=True)
    )


def _voided_extra(voided: SignupLedgerEntry) -> dict[str, Any]:
    carried = {
        key: value
        for key, value in ((voided.before or {}).get("extra") or {}).items()
        if key != "staff_power"
    }
    return {**carried, "voided_entry_id": voided.pk}


@transaction.atomic
def void_withdrawal(
    signup: EventSignup,
    *,
    actor: SignupActor,
    reason: str = "",
    acknowledged_codes: Collection[str] = (),
) -> EventSignup:
    """Restore a removed signup to the exact place its latest withdrawal,
    decline or rejection took it from."""
    locked = lock_event(signup.event)
    signup.refresh_from_db(
        from_queryset=EventSignup.objects.select_for_update()
        .nocache()
        .select_related("event", "user__base_profile")
    )
    if locked.state not in VOIDABLE_EVENT_STATES:
        raise ValueError(NOT_ACCEPTING_MESSAGE)
    if signup.status not in VOIDABLE_STATUSES:
        raise ValueError(VOID_NOT_REMOVED_MESSAGE)
    voided = latest_restorable_withdrawal(signup)
    if voided is None:
        raise ValueError(VOID_NO_HISTORY_MESSAGE)
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.VOIDED_WITHDRAWAL, reason=reason
    )
    before = _ranked_snapshot(signup)
    snap = SignupSnapshot.model_validate(voided.before)
    overridden = _check_void_overrides(
        signup, locked, snap, acknowledged_codes=acknowledged_codes, reason=reason
    )
    check = live_ready_check(locked, lock=True)

    restore_place(signup, snap)
    signup.waitlist_position = (
        next_waitlist_position(locked)
        if signup.status == SignupStatus.WAITLISTED
        else None
    )
    eligibility = _restored_eligibility(signup, locked)
    placed = sync_placement_from_status(signup, locked)
    signup.save(
        update_fields=["waitlist_position", *eligibility, *placed, "updated_at"]
    )
    _roster_add_if_joins(signup)

    void_entry = _record_leaf(
        signup,
        event=locked,
        actor=actor,
        action=SignupAction.VOIDED_WITHDRAWAL,
        before=before,
        after=snapshot(
            signup,
            extra=_voided_extra(voided),
            waitlist_rank=waitlist_rank(signup),
        ),
        reason=reason,
        rules_overridden=overridden,
        caused_by=voided,
        correlation_id=f"rc{check.pk}:void" if check is not None else "",
    )
    enrol_signup_if_live(signup, actor=actor)
    promoted = refill_event(locked, cause=void_entry)
    if any(p.pk == signup.pk for p in promoted):
        _reread_signup(signup)
    if check is not None and signup.status in seat_holding_statuses(locked):
        check.entries.filter(
            signup_id=signup.pk, state=ReadyCheckEntryState.DROPPED
        ).update(state=ReadyCheckEntryState.EXCUSED)
    invalidate_after_commit(signup, locked)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(locked))
    signup_id, event_id, voided_id = signup.pk, locked.pk, voided.pk
    restored_status = str(snap.status)
    transaction.on_commit(
        lambda: logger.info(
            "signup_withdrawal_voided",
            system="events",
            subsystem="void",
            signup_id=signup_id,
            event_id=event_id,
            voided_entry_id=voided_id,
            restored_status=restored_status,
            overridden=overridden,
        )
    )
    return signup
