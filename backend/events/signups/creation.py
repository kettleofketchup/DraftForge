"""MAIN and Maybe mutation leaves; callers provide an event locked in a transaction."""

from collections.abc import Sequence
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.cache_utils import invalidate_after_commit
from app.models import CustomUser
from events import discord as events_discord
from events.constants import (
    Commitment,
    SignupAction,
    SignupStatus,
    SignupType,
)
from events.eligibility import clear_eligibility, eligibility_values
from events.eligibility_contract.reasons import EligibilityResult
from events.models import Event, EventSignup, EventTeam
from events.ready_check_constants import REMOVED_SIGNUP_STATUSES
from events.roster import _roster_add_if_joins, _roster_remove_if_left
from events.rosters.placement import (
    clear_placement,
    place_new_signup,
    release_and_refill,
)
from events.schemas import SignupSnapshot
from events.signup_windows import is_late
from events.signups.ledger import SignupActor, snapshot
from events.signups.line import (
    forfeits_on_withdraw,
    restamp_to_back,
    restamps_on_switch,
    start_first_fields,
)
from events.signups.recording import _by_member, _ranked_snapshot, _record_leaf
from events.signups.requirements import _decide_signup_status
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


def create_main_signup(
    locked: Event,
    user: CustomUser,
    *,
    existing: EventSignup | None,
    result: EligibilityResult,
    actor: SignupActor,
    event_team: EventTeam | None = None,
    for_staff_placement: bool = False,
    reason: str = "",
    rules_overridden: Sequence[str] = (),
) -> EventSignup:
    """Persist an already-decided MAIN signup under the caller's event lock.

    A staff placement's status ignores ``result``: staff overrode it."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("Signup creation requires an active transaction.")
    event = locked
    action = _create_action(existing, for_staff_placement=for_staff_placement)
    signup_type = SignupType.TEAM if event_team else SignupType.USER
    eligibility = eligibility_values(result)

    # Late self sign-ups never enter a running roll call or event directly.
    late = not for_staff_placement and is_late(locked, timezone.now())
    decided = _decide_signup_status(
        event, EligibilityResult() if for_staff_placement else result
    )
    before: SignupSnapshot | None = None
    if existing is None:
        signup = EventSignup(
            event=event,
            user=user,
            event_team=event_team,
            signup_type=signup_type,
            self_made=not for_staff_placement,
            staff_placed=for_staff_placement,
            joined_late=late,
            **eligibility,
        )
        place_new_signup(signup, event=locked, seated_status=decided, late=late)
        signup.save()
        status = signup.status
    else:
        before = _ranked_snapshot(existing)
        prior_status = existing.status
        restamp = _return_restamp_reason(
            existing, locked, for_staff_placement=for_staff_placement
        )
        existing.event = locked
        existing.commitment = Commitment.MAIN
        existing.event_team = event_team
        existing.signup_type = signup_type
        existing.self_made = not for_staff_placement
        existing.staff_placed = for_staff_placement
        existing.joined_late = late
        for name, value in eligibility.items():
            setattr(existing, name, value)
        placed = place_new_signup(
            existing, event=locked, seated_status=decided, late=late
        )
        status = existing.status
        fields = [
            *placed,
            "commitment",
            "event_team",
            "signup_type",
            "self_made",
            "staff_placed",
            "joined_late",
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

    if status != SignupStatus.WAITLISTED:
        _roster_add_if_joins(signup)
    _record_leaf(
        signup,
        event=locked,
        actor=actor,
        action=action,
        before=before,
        after=_ranked_snapshot(signup),
        reason=reason,
        rules_overridden=rules_overridden,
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


def create_maybe_signup(
    locked: Event,
    user: CustomUser,
    *,
    existing: EventSignup | None,
    actor: SignupActor,
) -> EventSignup:
    """Persist an already-decided Maybe signup under the caller's event lock."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("Signup creation requires an active transaction.")
    event = locked
    action = _create_action(existing, for_staff_placement=False)
    before: SignupSnapshot | None = None
    prior_status: str | None = None
    prior_roster_id: int | None = None
    if existing is None:
        signup = EventSignup.objects.create(
            event=event,
            user=user,
            status=SignupStatus.TENTATIVE,
            self_made=True,
        )
    else:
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
        existing.staff_placed = False
        existing.waitlist_position = None
        existing.event_team = None
        existing.signup_type = SignupType.USER
        prior_roster_id = existing.roster_id
        fields = [
            "status",
            "commitment",
            "self_made",
            "staff_placed",
            "waitlist_position",
            "event_team",
            "signup_type",
            *clear_eligibility(existing),
            *clear_placement(existing),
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
    if prior_status is not None:
        release_and_refill(
            signup,
            prior_status=prior_status,
            prior_roster_id=prior_roster_id,
            cause=entry,
        )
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
