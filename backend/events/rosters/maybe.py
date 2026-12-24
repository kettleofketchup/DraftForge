"""Maybe RSVPs on the fill list (rules maybe-on-fill, maybe-no-special-seat)."""

from django.utils import timezone

from events.constants import (
    SEAT_HOLDING_STATUSES,
    Commitment,
    MaybePlacement,
    RestrictedMemberPolicy,
    SignupStatus,
)
from events.models import Event, EventRosterSeat, EventSignup
from events.ready_check_constants import REMOVED_SIGNUP_STATUSES
from events.rosters.placement import apply_decision, decide_placement
from org.models import OrgUser
from org.restrictions.queries import active_restriction


def maybe_on_fill_list(event: Event) -> bool:
    return event.maybe_placement == MaybePlacement.FILL_LIST


def is_maybe_in_line(signup: EventSignup) -> bool:
    """A Maybe RSVP still in line: tentative, on the fill list, or seated."""
    if signup.status == SignupStatus.TENTATIVE:
        return True
    return (
        signup.commitment == Commitment.MAYBE
        and signup.status not in REMOVED_SIGNUP_STATUSES
    )


def is_seated_maybe(signup: EventSignup) -> bool:
    return (
        signup.commitment == Commitment.MAYBE and signup.status in SEAT_HOLDING_STATUSES
    )


def place_maybe(signup: EventSignup, *, event: Event) -> list[str]:
    """Put a Maybe row on the fill list at its gate tier; never seat it."""
    decision = decide_placement(event, signup.user_id, can_seat=False)
    return apply_decision(
        signup, decision, seated_status=SignupStatus.WAITLISTED, event=event
    )


def may_take_special_seat(signup: EventSignup, seat: EventRosterSeat) -> bool:
    return signup.commitment != Commitment.MAYBE or seat.maybe_allowed


def restricted_to_maybe(event: Event, user_id: int) -> bool:
    """A member held to Maybe-only RSVPs: the engine never promotes their row."""
    if event.restricted_member_policy != RestrictedMemberPolicy.MAYBE_ONLY:
        return False
    org_user = (
        OrgUser.objects.nocache()
        .filter(organization_id=event.organization_id, user_id=user_id)
        .first()
    )
    return org_user is not None and (
        active_restriction(org_user, timezone.now()) is not None
    )


def release_special_seats(signup: EventSignup) -> None:
    """A row leaving its seat for the fill list gives up any special seat."""
    EventRosterSeat.objects.filter(signup=signup).update(
        signup=None, granted_by=None, granted_at=None
    )
