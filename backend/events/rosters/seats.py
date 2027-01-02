"""Staff seat operations: grant, release, hold and cancel a hold (#522).

Reserved, captain and held seats are filled only here, never by the engine.
Every special seat counts against its roster's capacity, filled or not
(``open_general_seats``), so moving a member into one never displaces anyone.
"""

from typing import Literal

from django.db import transaction
from django.utils import timezone

from common.cache_utils import invalidate_after_commit
from events import discord as events_discord
from events.constants import (
    SEAT_HOLDING_STATUSES,
    Commitment,
    EventState,
    SeatKind,
    SignupAction,
    SignupStatus,
)
from events.eligibility import clear_eligibility
from events.models import Event, EventRoster, EventRosterSeat, EventSignup
from events.ready_check_constants import REMOVED_SIGNUP_STATUSES
from events.ready_check_core import enrol_signup_if_live
from events.roster import _roster_add_if_joins, _roster_remove_if_left
from events.rosters.placement import (
    empty_seat,
    event_rosters,
    next_waitlist_position,
    open_general_seats,
    refill_event,
    requeue_placement,
    seat_on,
)
from events.signups.capacity import lock_event
from events.signups.ledger import SignupActor
from events.signups.lifecycle import cancel_signup
from events.signups.overrides import StaffReasonRequired
from events.signups.placement import staff_placement_states
from events.signups.recording import _ranked_snapshot, _record_leaf
from events.signups.reread import _reread_signup
from telemetry.logging import get_logger

log = get_logger(__name__)

ReleaseTo = Literal["fill", "none"]

SEAT_TAKEN_MESSAGE = "This seat is taken. Release it first."
SEAT_EMPTY_MESSAGE = "This seat is empty."
SEAT_OTHER_EVENT_MESSAGE = "That signup is for another event."
SEAT_REMOVED_MESSAGE = "This member is no longer signed up."
SEAT_MAYBE_MESSAGE = "Members who said Maybe can only take a seat that allows Maybe."
SEAT_STATE_MESSAGE = "Seats can't be changed in this event state."
HOLD_FULL_MESSAGE = "No open seat on this roster to hold."
HOLD_NOTE_MESSAGE = "Say who the seat is held for."
NOT_HELD_MESSAGE = "Only a held seat can be cancelled."
HOLD_FILLED_MESSAGE = "Release the seat before cancelling the hold."

_CLOSED_STATES: frozenset[str] = frozenset({EventState.COMPLETED, EventState.CANCELLED})


class SeatRefused(ValueError):
    pass


def _require(reason: str) -> str:
    trimmed = reason.strip()
    if not trimmed:
        raise StaffReasonRequired()
    return trimmed


def _locked_seat(seat: EventRosterSeat) -> tuple[Event, EventRosterSeat]:
    event = lock_event(seat.roster.event)
    fresh = (
        EventRosterSeat.objects.select_for_update()
        .nocache()
        .select_related("roster")
        .get(pk=seat.pk)
    )
    fresh.roster.event = event
    return event, fresh


def _seat_extra(seat: EventRosterSeat) -> dict[str, object]:
    return {
        "seat_id": seat.pk,
        "seat_kind": seat.kind,
        "roster_key": seat.roster.key,
    }


def _notify(event: Event, *objs: object) -> None:
    invalidate_after_commit(*objs, event)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(event))


def _check_grantable(event: Event, seat: EventRosterSeat, signup: EventSignup) -> None:
    if signup.event_id != event.pk:
        raise SeatRefused(SEAT_OTHER_EVENT_MESSAGE)
    if event.state not in staff_placement_states(event):
        raise SeatRefused(SEAT_STATE_MESSAGE)
    if seat.signup_id is not None:
        raise SeatRefused(SEAT_TAKEN_MESSAGE)
    if signup.status in REMOVED_SIGNUP_STATUSES:
        raise SeatRefused(SEAT_REMOVED_MESSAGE)
    if not _may_take_special_seat(signup, seat):
        raise SeatRefused(SEAT_MAYBE_MESSAGE)


# Same rule as #1313's events.rosters.maybe.may_take_special_seat; call it once merged.
def _may_take_special_seat(signup: EventSignup, seat: EventRosterSeat) -> bool:
    maybe = (
        signup.status == SignupStatus.TENTATIVE or signup.commitment == Commitment.MAYBE
    )
    return not maybe or seat.maybe_allowed


def carry_seat_on_merge(discarded: EventSignup, kept: EventSignup) -> dict[str, object]:
    """Move a discarded duplicate's seat, grant intact, to the kept row, or
    empty it when the kept row holds its own. The caller locks and refills."""
    seat = (
        EventRosterSeat.objects.select_for_update()
        .nocache()
        .select_related("roster")
        .filter(signup=discarded)
        .first()
    )
    if seat is None:
        return {}
    extra = _seat_extra(seat)
    kept_holds = EventRosterSeat.objects.nocache().filter(signup=kept).exists()
    if kept_holds or not _may_take_special_seat(kept, seat):
        empty_seat(seat)
        extra["seat_vacated"] = True
    else:
        seat.signup = kept
        seat.save(update_fields=["signup"])
        kept.save(update_fields=[*seat_on(kept, seat.roster), "updated_at"])
        extra["seat_carried"] = True
    invalidate_after_commit(seat)
    return extra


@transaction.atomic
def grant_seat(
    seat: EventRosterSeat,
    signup: EventSignup,
    *,
    actor: SignupActor,
    reason: str,
) -> EventRosterSeat:
    """Move the signup from wherever it is into the seat and refill its old place."""
    event, seat = _locked_seat(seat)
    _reread_signup(signup)
    signup.event = event
    _check_grantable(event, seat, signup)
    reason = _require(reason)

    before = _ranked_snapshot(signup)
    was_seated = signup.status in SEAT_HOLDING_STATUSES
    prior_seat = (
        EventRosterSeat.objects.select_for_update()
        .nocache()
        .filter(signup=signup)
        .first()
    )
    left_general = was_seated and prior_seat is None
    if prior_seat is not None:
        empty_seat(prior_seat)

    fields = ["status", "waitlist_position", "updated_at"]
    if not was_seated:
        signup.status = SignupStatus.APPROVED
        fields += clear_eligibility(signup)
    signup.waitlist_position = None
    fields += seat_on(signup, seat.roster)
    signup.save(update_fields=fields)
    _roster_add_if_joins(signup)

    seat.signup = signup
    seat.granted_by = actor.user
    seat.granted_at = timezone.now()
    seat.save(update_fields=["signup", "granted_by", "granted_at"])

    entry = _record_leaf(
        signup,
        event=event,
        actor=actor,
        action=SignupAction.SEAT_GRANTED,
        before=before,
        extra=_seat_extra(seat),
        reason=reason,
    )
    if not was_seated and event.state == EventState.ROLL_CALL:
        enrol_signup_if_live(signup, actor=actor)
    log.info(
        "seat_granted",
        system="events",
        subsystem="rosters",
        event_id=event.pk,
        roster_id=seat.roster_id,
        seat_id=seat.pk,
        seat_kind=seat.kind,
        signup_id=signup.pk,
        actor_id=actor.user.pk if actor.user is not None else None,
        from_status=before.status,
    )
    if left_general:
        refill_event(event, cause=entry, actor=actor, exclude=(signup.pk,))
    _notify(event, signup, seat)
    return seat


@transaction.atomic
def release_seat(
    seat: EventRosterSeat,
    *,
    actor: SignupActor,
    reason: str,
    to: ReleaseTo = "fill",
) -> EventRosterSeat:
    """Empty the seat. ``fill`` puts the member back in line on the seat's roster
    and refills by the roster's promotion policy; ``none`` withdraws them."""
    event, seat = _locked_seat(seat)
    if seat.signup_id is None:
        raise SeatRefused(SEAT_EMPTY_MESSAGE)
    reason = _require(reason)
    signup = EventSignup.objects.nocache().get(pk=seat.signup_id)
    _reread_signup(signup)
    signup.event = event
    extra = _seat_extra(seat)
    before = _ranked_snapshot(signup)
    empty_seat(seat)

    if to == "none":
        _record_leaf(
            signup,
            event=event,
            actor=actor,
            action=SignupAction.SEAT_RELEASED,
            before=before,
            extra=extra,
            reason=reason,
        )
        cancel_signup(signup, actor=actor, reason=reason)
    else:
        signup.status = SignupStatus.WAITLISTED
        signup.waitlist_position = next_waitlist_position(event)
        placed = requeue_placement(signup, event)
        signup.save(
            update_fields=["status", "waitlist_position", *placed, "updated_at"]
        )
        _roster_remove_if_left(signup)
        entry = _record_leaf(
            signup,
            event=event,
            actor=actor,
            action=SignupAction.SEAT_RELEASED,
            before=before,
            after=_ranked_snapshot(signup),
            extra=extra,
            reason=reason,
        )
        refill_event(event, cause=entry, actor=actor)
    log.info(
        "seat_released",
        system="events",
        subsystem="rosters",
        event_id=event.pk,
        roster_id=seat.roster_id,
        seat_id=seat.pk,
        seat_kind=seat.kind,
        signup_id=signup.pk,
        actor_id=actor.user.pk if actor.user is not None else None,
        to=to,
    )
    _notify(event, signup, seat)
    return seat


@transaction.atomic
def hold_seat(
    roster: EventRoster,
    *,
    actor: SignupActor,
    discord_id: str | None,
    note: str,
) -> EventRosterSeat:
    """Keep a seat for someone who has not signed up yet; staff grant it later."""
    event = lock_event(roster.event)
    roster.event = event
    if event.state in _CLOSED_STATES:
        raise SeatRefused(SEAT_STATE_MESSAGE)
    note = note.strip()
    if not note:
        raise SeatRefused(HOLD_NOTE_MESSAGE)
    first = roster.pk == event_rosters(event)[0].pk
    free = open_general_seats(event, roster, first=first)
    if free is not None and free <= 0:
        raise SeatRefused(HOLD_FULL_MESSAGE)
    seat = EventRosterSeat.objects.create(
        roster=roster,
        kind=SeatKind.HELD,
        held_for_discord_id=discord_id or "",
        held_for_note=note,
    )
    log.info(
        "seat_held",
        system="events",
        subsystem="rosters",
        event_id=event.pk,
        roster_id=roster.pk,
        seat_id=seat.pk,
        actor_id=actor.user.pk if actor.user is not None else None,
        has_discord_id=bool(discord_id),
    )
    _notify(event, seat)
    return seat


@transaction.atomic
def cancel_hold(seat: EventRosterSeat, *, actor: SignupActor) -> None:
    """Delete an empty held seat; the general seat it kept is refilled."""
    event, seat = _locked_seat(seat)
    if seat.kind != SeatKind.HELD:
        raise SeatRefused(NOT_HELD_MESSAGE)
    if seat.signup_id is not None:
        raise SeatRefused(HOLD_FILLED_MESSAGE)
    seat_id, roster_id = seat.pk, seat.roster_id
    seat.delete()
    log.info(
        "seat_hold_cancelled",
        system="events",
        subsystem="rosters",
        event_id=event.pk,
        roster_id=roster_id,
        seat_id=seat_id,
        actor_id=actor.user.pk if actor.user is not None else None,
    )
    refill_event(event, cause=None, actor=actor)
    _notify(event)
