"""Staff seat operations: grant, release, hold and cancel a hold (#522).

Reserved, captain and held seats are filled only here, never by the engine.
Every special seat counts against its roster's capacity, filled or not
(``open_general_seats``), so moving a member into one never displaces anyone.
"""

from collections.abc import Collection
from typing import Literal

from django.db import transaction

from app.cache_utils import invalidate_after_commit
from events import discord as events_discord
from events.constants import EventState, SeatKind, SignupAction, SignupStatus
from events.models import Event, EventRoster, EventRosterSeat, EventSignup
from events.roster import _roster_remove_if_left
from events.rosters.placement import (
    empty_seat,
    event_rosters,
    next_waitlist_position,
    open_general_seats,
    refill_event,
    requeue_placement,
    seat_on,
)
from events.rosters.seat_grant import (
    SEAT_OTHER_EVENT_MESSAGE,
    SEAT_STATE_MESSAGE,
    SeatRefused,
    may_take_special_seat,
    require_seat_reason,
    seat_extra,
)
from events.rosters.staff import PlacementFacts, PlacementTarget, staff_place
from events.signups.capacity import lock_event
from events.signups.ledger import SignupActor
from events.signups.lifecycle import cancel_signup
from events.signups.recording import _ranked_snapshot, _record_leaf
from events.signups.reread import _reread_signup
from telemetry.logging import get_logger

log = get_logger(__name__)

ReleaseTo = Literal["fill", "none"]

SEAT_EMPTY_MESSAGE = "This seat is empty."
HOLD_FULL_MESSAGE = "No open seat on this roster to hold."
HOLD_NOTE_MESSAGE = "Say who the seat is held for."
NOT_HELD_MESSAGE = "Only a held seat can be cancelled."
HOLD_FILLED_MESSAGE = "Release the seat before cancelling the hold."

_CLOSED_STATES: frozenset[str] = frozenset({EventState.COMPLETED, EventState.CANCELLED})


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


def _notify(event: Event, *objs: object) -> None:
    invalidate_after_commit(*objs, event)
    transaction.on_commit(lambda: events_discord.notify_signup_changed(event))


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
    extra = seat_extra(seat)
    kept_holds = EventRosterSeat.objects.nocache().filter(signup=kept).exists()
    if kept_holds or not may_take_special_seat(kept, seat):
        empty_seat(seat)
        extra["seat_vacated"] = True
    else:
        seat.signup = kept
        seat.save(update_fields=["signup"])
        kept.save(update_fields=[*seat_on(kept, seat.roster), "updated_at"])
        extra["seat_carried"] = True
    invalidate_after_commit(seat)
    return extra


def grant_seat(
    seat: EventRosterSeat,
    signup: EventSignup,
    *,
    actor: SignupActor,
    reason: str,
    acknowledged_codes: Collection[str] = (),
) -> EventRosterSeat:
    """Move the signup from wherever it is into the seat and refill its old place."""
    if signup.event_id != seat.roster.event_id:
        raise SeatRefused(SEAT_OTHER_EVENT_MESSAGE)
    staff_place(
        signup,
        target=PlacementTarget(seat.roster.key, "seat", seat_id=seat.pk),
        actor=actor,
        reason=reason,
        acknowledged=acknowledged_codes,
        facts=PlacementFacts(None, None),
        action=SignupAction.SEAT_GRANTED,
    )
    return EventRosterSeat.objects.nocache().select_related("roster").get(pk=seat.pk)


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
    reason = require_seat_reason(reason)
    signup = EventSignup.objects.nocache().get(pk=seat.signup_id)
    _reread_signup(signup)
    signup.event = event
    extra = seat_extra(seat)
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
