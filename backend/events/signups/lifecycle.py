"""Signup lifecycle actions, from sign-up through approval to withdrawal."""

from collections.abc import Collection, Sequence
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser
from common.cache_utils import invalidate_after_commit
from events import discord as events_discord
from events.constants import (
    Commitment,
    EventState,
    SignupAction,
    SignupStatus,
)
from events.eligibility import clear_eligibility, evaluate_signup
from events.eligibility.context import MembershipFacts
from events.models import Event, EventSignup, EventTeam
from events.ready_check_constants import (
    DROPPED_SIGNUP_MESSAGE,
    REMOVED_SIGNUP_STATUSES,
    ReadyCheckEntryState,
)
from events.ready_check_core import enrol_signup_if_live, live_ready_check
from events.roster import _roster_add_if_joins, _roster_remove_if_left
from events.rosters.maybe import is_maybe_in_line
from events.rosters.placement import (
    HELD_PLACEMENTS,
    clear_placement,
    event_rosters,
    has_open_seat_for,
    release_and_refill,
    seat_on,
)
from events.signups.admission import (
    NOT_ACCEPTING_MESSAGE,
    admit_signup,
)
from events.signups.capacity import lock_event
from events.signups.creation import _create_action as _create_action
from events.signups.creation import create_main_signup
from events.signups.ledger import SignupActor, require_staff_reason, snapshot
from events.signups.overrides import (
    OverrideRequired,
    check_overrides,
    org_override_settings,
)
from events.signups.placement import placement_violations, staff_placement_states
from events.signups.recording import (
    _by_member,
    _ranked_snapshot,
    _record_leaf,
    _require_reason,
)
from events.signups.reread import _reread_event, _reread_signup
from notifications.signup_receipts import enqueue_web_signup_receipt
from org.membership import resolve_or_create_org_user
from org.mmr import game_for_event
from org.mmr_official import apply_official_org_mmr
from org.standing import api as standing
from telemetry.logging import get_logger

logger = get_logger(__name__)


def _existing_signup_or_refuse(event: Event, user: CustomUser) -> EventSignup | None:
    """The user's returnable signup on the event, or None; raise if it can't return."""
    existing = (
        EventSignup.objects.nocache()
        .select_related("user__base_profile")
        .filter(event=event, user=user)
        .first()
    )
    if existing:
        logger.info(
            "signup_existing_found",
            system="events",
            subsystem="services",
            user_id=user.pk,
            event_id=event.pk,
            status=existing.status,
            signup_id=existing.id,
        )
        if existing.status == SignupStatus.DROPPED:
            raise ValueError(DROPPED_SIGNUP_MESSAGE)
        returnable = existing.status in _RETURNABLE_STATUSES or (
            existing.status == SignupStatus.WAITLISTED and is_maybe_in_line(existing)
        )
        if not returnable:
            raise ValueError("User has already signed up for this event.")
    return existing


@transaction.atomic
def _create_signup(
    event: Event,
    user: CustomUser,
    event_team: EventTeam | None = None,
    *,
    actor: SignupActor,
    for_staff_placement: bool = False,
    reason: str = "",
    rules_overridden: Sequence[str] = (),
) -> EventSignup:
    """Internal: create a signup, or bring the user's CANCELLED, REJECTED or
    TENTATIVE row back in place, with no state check.

    Handles waitlist placement, auto-approve / auto-confirm, the line rules,
    tournament addition, and notify hooks. State authorization is the caller's job.

    INVARIANT: invalidate_after_commit MUST be registered before any transaction.on_commit
    notify hook. Notify handlers may re-query, and reading through a stale cache would
    re-warm it with stale data.
    """
    existing = _existing_signup_or_refuse(event, user)
    result = evaluate_signup(event, user, for_staff_placement=for_staff_placement)
    locked = lock_event(event)
    return create_main_signup(
        locked,
        user,
        existing=existing,
        result=result,
        actor=actor,
        event_team=event_team,
        for_staff_placement=for_staff_placement,
        reason=reason,
        rules_overridden=rules_overridden,
    )


_RETURNABLE_STATUSES: frozenset[str] = frozenset(
    {SignupStatus.CANCELLED, SignupStatus.REJECTED, SignupStatus.TENTATIVE}
)


@transaction.atomic
def process_rsvp(
    event: Event,
    user: CustomUser,
    event_team: EventTeam | None = None,
    *,
    actor: SignupActor,
    membership: MembershipFacts | None = None,
    actor_membership: MembershipFacts | None = None,
) -> EventSignup:
    """Public-path signup. Self-serve admission applies (events.signups.admission)."""
    logger.info(
        "process_rsvp_started",
        system="events",
        subsystem="services",
        event_id=event.pk,
        user_id=user.pk,
    )
    signup = admit_signup(
        event,
        user,
        intent=Commitment.MAIN,
        actor=actor,
        event_team=event_team,
        membership=membership,
        actor_membership=actor_membership,
    )
    # Defer signup_created log until the outermost atomic commits — otherwise
    # rollback paths produce a log claiming a signup that doesn't persist.
    transaction.on_commit(
        lambda: logger.info(
            "signup_created",
            system="events",
            subsystem="services",
            signup_id=signup.pk,
            status=signup.status,
            event_id=event.pk,
            user_id=user.pk,
        )
    )
    enqueue_web_signup_receipt(signup, actor=actor)
    return signup


@transaction.atomic
def create_tentative_signup(
    event: Event,
    user: CustomUser,
    *,
    actor: SignupActor,
    membership: MembershipFacts | None = None,
) -> EventSignup:
    """Mark the user Maybe (TENTATIVE), in place on any existing row.

    Funnel point for both the DRF action and the Discord tentative button.

    Behavior:
      - Self-serve admission applies (events.signups.admission).
      - If existing TENTATIVE signup -> raise ValueError (already tentative).
      - If existing DROPPED signup -> raise ValueError; the row is kept.
      - If existing seat-holding or WAITLISTED row -> switch it to Maybe in
        place; a freed seat promotes from the waitlist.
      - If existing CANCELLED/REJECTED row -> bring it back as Maybe in place.
      - Records one ledger entry and dispatches notify_signup_changed once.
    """
    signup = admit_signup(
        event,
        user,
        intent=Commitment.MAYBE,
        actor=actor,
        membership=membership,
    )
    enqueue_web_signup_receipt(signup, actor=actor)
    return signup


@transaction.atomic
def decline_signup(
    event: Event, user: CustomUser, *, actor: SignupActor
) -> EventSignup:
    """Record that a user declined an event.

    Withdraws an existing active/tentative signup, or creates a CANCELLED row so
    a user who never signed up still appears in the Declined list.
    Raises ValueError if the user has already declined.
    """
    event = _reread_event(event)
    existing = (
        EventSignup.objects.nocache()
        .select_related("user__base_profile")
        .filter(event=event, user=user)
        .first()
    )
    if existing is None:
        signup = EventSignup.objects.create(
            event=event, user=user, status=SignupStatus.CANCELLED
        )
        _record_leaf(
            signup, event=event, actor=actor, action=SignupAction.DECLINED, before=None
        )
        invalidate_after_commit(signup, event)
        transaction.on_commit(lambda: events_discord.notify_signup_changed(event))
        return signup

    if existing.status in REMOVED_SIGNUP_STATUSES:
        raise ValueError("Already declined")
    before = _ranked_snapshot(existing)
    prior_roster_id = existing.roster_id
    prior_status = _withdraw(existing, by_member=_by_member(actor))
    entry = _record_leaf(
        existing,
        event=event,
        actor=actor,
        action=SignupAction.DECLINED,
        before=before,
    )
    release_and_refill(
        existing,
        prior_status=prior_status,
        prior_roster_id=prior_roster_id,
        cause=entry,
    )
    invalidate_after_commit(existing, event)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(event))
    return existing


def _placement_overrides(
    event: Event,
    user: CustomUser,
    *,
    actor: SignupActor,
    reason: str,
    acknowledged_codes: Collection[str],
    membership: MembershipFacts | None,
) -> list[str]:
    violations = placement_violations(
        event, user, actor=actor.user, now=timezone.now(), membership=membership
    )
    try:
        return check_overrides(
            violations,
            org_settings=org_override_settings(event.organization_id)
            if event.organization_id
            else None,
            acknowledged=acknowledged_codes,
            reason=reason,
        )
    except OverrideRequired as exc:
        logger.info(
            "staff_placement_override_required",
            system="events",
            subsystem="services",
            event_id=event.pk,
            user_id=user.pk,
            codes=[v.code for v in exc.violations],
        )
        raise


@transaction.atomic
def staff_add_signup(
    event: Event,
    user: CustomUser,
    event_team: EventTeam | None = None,
    *,
    actor: SignupActor,
    reason: str = "",
    acknowledged_codes: Collection[str] = (),
    membership: MembershipFacts | None = None,
) -> EventSignup:
    """Staff placement: overrides every eligibility rule once staff confirm
    them with a reason (OverrideRequired / OverrideReasonRequired otherwise).
    Allowed in the states the close mode accepts, and always in roll call."""
    if event.state not in staff_placement_states(event):
        raise ValueError(NOT_ACCEPTING_MESSAGE)
    _existing_signup_or_refuse(event, user)
    overridden = _placement_overrides(
        event,
        user,
        actor=actor,
        reason=reason,
        acknowledged_codes=acknowledged_codes,
        membership=membership,
    )
    reason = require_staff_reason(
        event_id=event.pk,
        policy=event.staff_reason_policy,
        actor=actor,
        subject_id=user.pk,
        action=SignupAction.STAFF_ADDED,
        from_status=None,
        reason=reason,
    )
    # Admin-added users join the organization so per-org data (MMR, history)
    # has somewhere to live before they're approved.
    if event.organization_id:
        resolve_or_create_org_user(user, event.organization)
    signup = _create_signup(
        event,
        user,
        event_team=event_team,
        actor=actor,
        for_staff_placement=True,
        reason=reason,
        rules_overridden=overridden,
    )
    if event.state == EventState.ROLL_CALL:
        lock_event(event)
        enrol_signup_if_live(signup, actor=actor)
    return signup


APPROVABLE_STATUSES = [
    SignupStatus.RSVP,
    SignupStatus.PENDING_APPROVAL,
    SignupStatus.WAITLISTED,
]


@transaction.atomic
def approve_signup(
    signup: EventSignup,
    mmr_override: int | None = None,
    *,
    actor: SignupActor,
    reason: str = "",
) -> EventSignup:
    """Approve a signup, optionally setting the user's MMR."""
    lock_event(signup.event)
    _reread_signup(signup)
    if signup.status not in APPROVABLE_STATUSES:
        raise ValueError(f"Cannot approve signup in '{signup.status}' status.")
    _check_seat_for_approval(signup)
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.APPROVED, reason=reason
    )
    in_roll_call = signup.event.state == EventState.ROLL_CALL
    before = _ranked_snapshot(signup)
    extra: dict[str, Any] | None = None

    if mmr_override is not None:
        if signup.event.organization_id is None:
            raise ValueError("Cannot set MMR for an event without an organization.")
        org_user = resolve_or_create_org_user(signup.user, signup.event.organization)
        game_type = game_for_event(signup.event)
        apply_official_org_mmr(
            org_user,
            game_type,
            mmr_override,
            actor=actor.user,
            source="event_approve",
            extra_log={"event_id": signup.event.pk},
            log_unchanged=True,
        )
        extra = {"mmr_override": mmr_override, "game_type": int(game_type)}

    signup.status = SignupStatus.APPROVED
    signup.waitlist_position = None
    cleared = clear_eligibility(signup)
    placed = seat_on(signup, signup.roster or event_rosters(signup.event)[0])
    signup.save(
        update_fields=["status", "waitlist_position", *cleared, *placed, "updated_at"]
    )
    _roster_add_if_joins(signup)
    _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.APPROVED,
        before=before,
        extra=extra,
        reason=reason,
    )
    if in_roll_call:
        enrol_signup_if_live(signup, actor=actor)
    invalidate_after_commit(signup, signup.event)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(signup.event))
    return signup


NOT_SORTED_MESSAGE = "Place this member on a roster first."
NO_OPEN_SEAT_MESSAGE = "No open seat on this roster."


def _check_seat_for_approval(signup: EventSignup) -> None:
    """A fill-list member is approved only into an open seat."""
    if signup.status != SignupStatus.WAITLISTED:
        return
    if signup.placement in HELD_PLACEMENTS:
        raise ValueError(NOT_SORTED_MESSAGE)
    if not has_open_seat_for(signup.event, signup):
        raise ValueError(NO_OPEN_SEAT_MESSAGE)


@transaction.atomic
def reject_signup(
    signup: EventSignup, *, actor: SignupActor, reason: str = ""
) -> EventSignup:
    _reread_signup(signup)
    if signup.status in REMOVED_SIGNUP_STATUSES:
        raise ValueError(f"Cannot reject signup in '{signup.status}' status.")
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.REJECTED, reason=reason
    )
    before = _ranked_snapshot(signup)
    prior_status, prior_roster_id = signup.status, signup.roster_id
    lock_event(signup.event)
    signup.status = SignupStatus.REJECTED
    signup.waitlist_position = None
    cleared = clear_placement(signup)
    signup.save(update_fields=["status", "waitlist_position", *cleared, "updated_at"])
    _roster_remove_if_left(signup)
    entry = _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.REJECTED,
        before=before,
        reason=reason,
    )
    release_and_refill(
        signup,
        prior_status=prior_status,
        prior_roster_id=prior_roster_id,
        cause=entry,
    )
    invalidate_after_commit(signup, signup.event)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(signup.event))
    return signup


@transaction.atomic
def confirm_signup(
    signup: EventSignup,
    *,
    actor: SignupActor,
    reason: str = "",
    fallback_reason: str = "",
    rules_overridden: Sequence[str] = (),
    correlation_id: str = "",
) -> EventSignup:
    """Confirm a signup (e.g., during roll call)."""
    _reread_signup(signup)
    if signup.status != SignupStatus.APPROVED:
        raise ValueError("Only approved signups can be confirmed.")
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.CONFIRMED, reason=reason
    )
    before = snapshot(signup)
    signup.status = SignupStatus.CONFIRMED
    signup.save(update_fields=["status", "updated_at"])
    _roster_add_if_joins(signup)
    _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.CONFIRMED,
        before=before,
        reason=reason or fallback_reason,
        rules_overridden=rules_overridden,
        correlation_id=correlation_id,
    )
    invalidate_after_commit(signup, signup.event)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(signup.event))
    return signup


def _check_withdrawable(signup: EventSignup) -> None:
    if signup.status in REMOVED_SIGNUP_STATUSES:
        raise ValueError(f"Cannot cancel signup in '{signup.status}' status.")


def _withdraw(signup: EventSignup, *, by_member: bool) -> str:
    _check_withdrawable(signup)
    prior_status = signup.status
    lock_event(signup.event)
    signup.status = SignupStatus.CANCELLED
    signup.waitlist_position = None
    cleared = clear_placement(signup)
    signup.save(update_fields=["status", "waitlist_position", *cleared, "updated_at"])
    standing.on_signup_withdrawn(signup, prior_status=prior_status, by_member=by_member)
    _roster_remove_if_left(signup)
    # Log on commit, not on entry — same reason as signup_created in process_rsvp:
    # callers may roll back the outer transaction, in which case the cancellation
    # never persisted.
    transaction.on_commit(
        lambda: logger.info(
            "signup_cancelled",
            system="events",
            subsystem="services",
            signup_id=signup.pk,
            prior_status=prior_status,
            event_id=signup.event_id,
            user_id=signup.user_id,
        )
    )
    return prior_status


@transaction.atomic
def cancel_signup(
    signup: EventSignup, *, actor: SignupActor, reason: str = ""
) -> EventSignup:
    _reread_signup(signup)
    _check_withdrawable(signup)
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.WITHDREW, reason=reason
    )
    before = _ranked_snapshot(signup)
    prior_roster_id = signup.roster_id
    prior_status = _withdraw(signup, by_member=_by_member(actor))
    entry = _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.WITHDREW,
        before=before,
        reason=reason,
    )
    release_and_refill(
        signup,
        prior_status=prior_status,
        prior_roster_id=prior_roster_id,
        cause=entry,
    )
    invalidate_after_commit(signup, signup.event)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(signup.event))
    return signup


@transaction.atomic
def unconfirm_signup(
    signup: EventSignup, *, actor: SignupActor, reason: str = ""
) -> EventSignup:
    """Revert a confirmed signup back to approved (e.g., during roll call adjustments)."""
    _reread_signup(signup)
    if signup.status != SignupStatus.CONFIRMED:
        raise ValueError("Only confirmed signups can be unconfirmed.")
    reason = _require_reason(
        signup, actor=actor, action=SignupAction.UNCONFIRMED, reason=reason
    )
    check = None
    if signup.event.state == EventState.ROLL_CALL:
        check = live_ready_check(lock_event(signup.event), lock=True)
    before = snapshot(signup)
    signup.status = SignupStatus.APPROVED
    signup.save(update_fields=["status", "updated_at"])
    _roster_remove_if_left(signup)
    if check is not None:
        check.entries.filter(
            signup_id=signup.pk, state=ReadyCheckEntryState.CONFIRMED
        ).update(
            state=ReadyCheckEntryState.PENDING, confirmed_via="", confirmed_at=None
        )
    _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.UNCONFIRMED,
        before=before,
        reason=reason,
        correlation_id=f"rc{check.pk}:unconfirm" if check is not None else "",
    )
    invalidate_after_commit(signup, signup.event)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(signup.event))
    return signup
