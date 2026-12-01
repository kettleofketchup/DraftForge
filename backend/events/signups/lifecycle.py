"""Signup lifecycle actions, from sign-up through approval to withdrawal."""

from collections.abc import Sequence
from typing import Any

from django.db import transaction

from app.cache_utils import invalidate_after_commit
from app.models import CustomUser
from events import discord as events_discord
from events.constants import (
    Commitment,
    EventState,
    SignupAction,
    SignupStatus,
    SignupType,
)
from events.eligibility import clear_eligibility, eligibility_values, evaluate_signup
from events.models import Event, EventSignup, EventTeam
from events.ready_check_constants import (
    DROPPED_SIGNUP_MESSAGE,
    REMOVED_SIGNUP_STATUSES,
    ReadyCheckEntryState,
)
from events.ready_check_core import enrol_signup_if_live, live_ready_check
from events.roster import _roster_add_if_joins, _roster_remove_if_left
from events.schemas import SignupSnapshot
from events.signups.admission import NOT_ACCEPTING_MESSAGE, ensure_self_serve
from events.signups.capacity import has_free_seat, lock_event, seat_holding_statuses
from events.signups.ledger import SignupActor, require_staff_reason, snapshot
from events.signups.line import (
    forfeits_on_withdraw,
    restamp_to_back,
    restamps_on_switch,
    start_first_fields,
)
from events.signups.recording import (
    _by_member,
    _ranked_snapshot,
    _record_leaf,
    _require_reason,
)
from events.signups.requirements import _decide_signup_status
from events.signups.reread import _reread_event, _reread_signup
from events.signups.waitlist import _next_waitlist_position, _promote_from_waitlist
from org.membership import resolve_or_create_org_user
from org.mmr import game_for_event
from org.mmr_official import apply_official_org_mmr
from org.standing import api as standing
from telemetry.logging import get_logger

logger = get_logger(__name__)


def _create_action(
    existing: EventSignup | None, *, for_staff_placement: bool
) -> SignupAction:
    if for_staff_placement:
        return SignupAction.STAFF_ADDED
    if existing is None:
        return SignupAction.SIGNED_UP
    if existing.status == SignupStatus.TENTATIVE:
        return SignupAction.SWITCHED_COMMITMENT
    if existing.first_signed_up_at is not None:
        return SignupAction.RESIGNED_UP
    return SignupAction.SIGNED_UP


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
        if existing.status not in _RETURNABLE_STATUSES:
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
    action = _create_action(existing, for_staff_placement=for_staff_placement)
    signup_type = SignupType.TEAM if event_team else SignupType.USER
    result = evaluate_signup(event, user, for_staff_placement=for_staff_placement)
    eligibility = eligibility_values(result)

    locked = lock_event(event)
    waitlisted = not has_free_seat(locked)
    status = (
        SignupStatus.WAITLISTED if waitlisted else _decide_signup_status(event, result)
    )
    waitlist_position = _next_waitlist_position(locked) if waitlisted else None
    before: SignupSnapshot | None = None
    if existing is None:
        signup = EventSignup.objects.create(
            event=event,
            user=user,
            event_team=event_team,
            signup_type=signup_type,
            status=status,
            waitlist_position=waitlist_position,
            self_made=not for_staff_placement,
            **eligibility,
        )
    else:
        before = _ranked_snapshot(existing)
        prior_status = existing.status
        restamp = _return_restamp_reason(
            existing, locked, for_staff_placement=for_staff_placement
        )
        existing.event = locked
        existing.status = status
        existing.commitment = Commitment.MAIN
        existing.event_team = event_team
        existing.signup_type = signup_type
        existing.self_made = not for_staff_placement
        existing.waitlist_position = waitlist_position
        for name, value in eligibility.items():
            setattr(existing, name, value)
        fields = [
            "status",
            "commitment",
            "event_team",
            "signup_type",
            "self_made",
            "waitlist_position",
            *eligibility,
            "updated_at",
        ]
        if restamp is not None:
            fields += restamp_to_back(existing, reason=restamp)
            if existing.first_signed_up_at is None:
                fields += start_first_fields(existing)
        existing.save(update_fields=fields)
        signup = existing
        context: dict[str, Any] = {
            "system": "events",
            "subsystem": "services",
            "signup_id": signup.pk,
            "user_id": user.pk,
            "event_id": event.pk,
            "prior_status": prior_status,
            "status": status,
            "restamp_reason": restamp,
        }
        if prior_status == SignupStatus.TENTATIVE:
            logger.info("signup_switched_to_main_in_place", **context)
        else:
            logger.info("signup_resigned_up_in_place", **context)

    if not waitlisted:
        _roster_add_if_joins(signup)
    _record_leaf(
        signup,
        event=locked,
        actor=actor,
        action=action,
        before=before,
        after=_ranked_snapshot(signup),
        reason=reason,
    )
    invalidate_after_commit(event)
    logger.info(
        "signup_post_commit_hooks_scheduled",
        system="events",
        subsystem="services",
        signup_id=signup.pk,
        event_id=event.pk,
    )
    transaction.on_commit(lambda: events_discord.notify_signup_changed(event))
    if status in (SignupStatus.CONFIRMED, SignupStatus.APPROVED):
        transaction.on_commit(
            lambda: events_discord.notify_mark_interested(event, user.pk)
        )
    return signup


_RETURNABLE_STATUSES: frozenset[str] = frozenset(
    {SignupStatus.CANCELLED, SignupStatus.REJECTED, SignupStatus.TENTATIVE}
)


def _return_restamp_reason(
    signup: EventSignup, event: Event, *, for_staff_placement: bool
) -> str | None:
    """Why a returning row goes to the back of the line, or None to keep its place."""
    if for_staff_placement:
        return "staff_add"
    if signup.first_signed_up_at is None:
        return "bare_decline"
    if signup.status == SignupStatus.TENTATIVE:
        return "switch" if restamps_on_switch(event) else None
    return "resign_up" if forfeits_on_withdraw(event) else None


@transaction.atomic
def process_rsvp(
    event: Event,
    user: CustomUser,
    event_team: EventTeam | None = None,
    *,
    actor: SignupActor,
) -> EventSignup:
    """Public-path signup. Self-serve admission applies (events.signups.admission)."""
    logger.info(
        "process_rsvp_started",
        system="events",
        subsystem="services",
        event_id=event.pk,
        user_id=user.pk,
    )
    event = _reread_event(event)
    ensure_self_serve(event, user, intent=Commitment.MAIN)
    signup = _create_signup(event, user, event_team=event_team, actor=actor)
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
    return signup


@transaction.atomic
def create_tentative_signup(
    event: Event, user: CustomUser, *, actor: SignupActor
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
    event = _reread_event(event)
    ensure_self_serve(event, user, intent=Commitment.MAYBE)

    locked = lock_event(event)
    existing = (
        EventSignup.objects.nocache()
        .select_related("user__base_profile")
        .filter(event=event, user=user)
        .first()
    )
    action = _create_action(existing, for_staff_placement=False)
    before: SignupSnapshot | None = None
    prior_status: str | None = None
    if existing is None:
        signup = EventSignup.objects.create(
            event=event,
            user=user,
            status=SignupStatus.TENTATIVE,
            self_made=True,
        )
    else:
        if existing.status == SignupStatus.TENTATIVE:
            raise ValueError("Already marked as tentative")
        if existing.status == SignupStatus.DROPPED:
            raise ValueError(DROPPED_SIGNUP_MESSAGE)
        before = _ranked_snapshot(existing)
        prior_status = existing.status
        withdrawing = prior_status not in REMOVED_SIGNUP_STATUSES
        if withdrawing:
            action = SignupAction.SWITCHED_COMMITMENT
        restamp = _maybe_restamp_reason(existing, locked)
        existing.event = locked
        existing.status = SignupStatus.TENTATIVE
        existing.commitment = Commitment.MAYBE
        existing.self_made = True
        existing.waitlist_position = None
        existing.event_team = None
        existing.signup_type = SignupType.USER
        fields = [
            "status",
            "commitment",
            "self_made",
            "waitlist_position",
            "event_team",
            "signup_type",
            *clear_eligibility(existing),
            "updated_at",
        ]
        if restamp is not None:
            fields += restamp_to_back(existing, reason=restamp)
            if existing.first_signed_up_at is None:
                fields += start_first_fields(existing)
        existing.save(update_fields=fields)
        signup = existing
        if withdrawing:
            standing.on_signup_withdrawn(
                signup, prior_status=prior_status, by_member=_by_member(actor)
            )
            _roster_remove_if_left(signup)
        context: dict[str, Any] = {
            "system": "events",
            "subsystem": "services",
            "signup_id": signup.pk,
            "user_id": user.pk,
            "event_id": event.pk,
            "prior_status": prior_status,
            "status": signup.status,
            "restamp_reason": restamp,
        }
        if withdrawing:
            logger.info("signup_switched_to_maybe_in_place", **context)
        else:
            logger.info("signup_resigned_up_in_place", **context)

    entry = _record_leaf(
        signup,
        event=locked,
        actor=actor,
        action=action,
        before=before,
        after=snapshot(signup, waitlist_rank=None),
    )
    if prior_status in seat_holding_statuses(locked):
        _promote_from_waitlist(locked, cause=entry)
    # invalidate_after_commit is on_commit-aware internally; do NOT wrap.
    invalidate_after_commit(signup, event)
    # notify_signup_changed is NOT on_commit-aware; wrap explicitly.
    transaction.on_commit(lambda: events_discord.notify_signup_changed(event))
    return signup


def _maybe_restamp_reason(signup: EventSignup, event: Event) -> str | None:
    """Why a row turning Maybe goes to the back of the line, or None to keep its place."""
    if signup.first_signed_up_at is None:
        return "bare_decline"
    if signup.status in REMOVED_SIGNUP_STATUSES:
        return "resign_up" if forfeits_on_withdraw(event) else None
    return "switch" if restamps_on_switch(event) else None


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
    prior_status = _withdraw(existing, by_member=_by_member(actor))
    entry = _record_leaf(
        existing,
        event=event,
        actor=actor,
        action=SignupAction.DECLINED,
        before=before,
    )
    if prior_status in seat_holding_statuses(event):
        _promote_from_waitlist(event, cause=entry)
    invalidate_after_commit(existing, event)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(event))
    return existing


@transaction.atomic
def staff_add_signup(
    event: Event,
    user: CustomUser,
    event_team: EventTeam | None = None,
    *,
    actor: SignupActor,
    reason: str = "",
) -> EventSignup:
    """Staff-path signup. Allowed during SIGNUPS_OPEN or ROLL_CALL."""
    if event.state not in (EventState.SIGNUPS_OPEN, EventState.ROLL_CALL):
        raise ValueError(NOT_ACCEPTING_MESSAGE)
    _existing_signup_or_refuse(event, user)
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
    signup.save(update_fields=["status", "waitlist_position", *cleared, "updated_at"])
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
    prior_status = signup.status
    signup.status = SignupStatus.REJECTED
    signup.waitlist_position = None
    signup.save(update_fields=["status", "waitlist_position", "updated_at"])
    _roster_remove_if_left(signup)
    entry = _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.REJECTED,
        before=before,
        reason=reason,
    )
    if prior_status in seat_holding_statuses(signup.event):
        _promote_from_waitlist(signup.event, cause=entry)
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
    signup.status = SignupStatus.CANCELLED
    signup.waitlist_position = None
    signup.save(update_fields=["status", "waitlist_position", "updated_at"])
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
    prior_status = _withdraw(signup, by_member=_by_member(actor))
    entry = _record_leaf(
        signup,
        event=signup.event,
        actor=actor,
        action=SignupAction.WITHDREW,
        before=before,
        reason=reason,
    )
    if prior_status in seat_holding_statuses(signup.event):
        _promote_from_waitlist(signup.event, cause=entry)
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
