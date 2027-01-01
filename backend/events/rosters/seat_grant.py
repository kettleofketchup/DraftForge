"""The seat-grant write and its refusals, shared by ``seats`` and ``staff``."""

from django.utils import timezone

from app.models import CustomUser
from events.constants import SEAT_HOLDING_STATUSES, Commitment, SignupStatus
from events.eligibility import clear_eligibility
from events.models import Event, EventRosterSeat, EventSignup
from events.rosters.placement import empty_seat, seat_on
from events.signups.overrides import StaffReasonRequired

SEAT_TAKEN_MESSAGE = "This seat is taken. Release it first."
SEAT_OTHER_EVENT_MESSAGE = "That signup is for another event."
SEAT_REMOVED_MESSAGE = "This member is no longer signed up."
SEAT_STATE_MESSAGE = "Seats can't be changed in this event state."
SEAT_NOT_ON_ROSTER_MESSAGE = "Seat not on this roster."


class SeatRefused(ValueError):
    pass


def require_seat_reason(reason: str) -> str:
    trimmed = reason.strip()
    if not trimmed:
        raise StaffReasonRequired()
    return trimmed


def seat_extra(seat: EventRosterSeat) -> dict[str, object]:
    return {
        "seat_id": seat.pk,
        "seat_kind": seat.kind,
        "roster_key": seat.roster.key,
    }


def may_take_special_seat(signup: EventSignup, seat: EventRosterSeat) -> bool:
    maybe = (
        signup.status == SignupStatus.TENTATIVE or signup.commitment == Commitment.MAYBE
    )
    return not maybe or seat.maybe_allowed


def write_seat_grant(
    event: Event,
    seat: EventRosterSeat,
    signup: EventSignup,
    *,
    granted_by: CustomUser | None,
) -> tuple[list[str], bool]:
    """Empty the row's prior seat, seat it and fill ``seat``. The caller saves
    the row with the returned fields; ``left_general`` means a general seat freed."""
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

    seat.signup = signup
    seat.granted_by = granted_by
    seat.granted_at = timezone.now()
    seat.save(update_fields=["signup", "granted_by", "granted_at"])
    return fields, left_general
