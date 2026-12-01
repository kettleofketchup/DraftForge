"""Whether a user plays in an event (lobby access)."""

from django.contrib.auth.models import AnonymousUser
from django.db import models

from app.models import CustomUser
from events.constants import REGISTERED_SIGNUP_STATUSES
from events.models import Event, EventSignup
from tournament.models import Team


def is_registered_for_event(
    user: CustomUser | AnonymousUser | None, event: Event
) -> bool:
    """The user plays in the event: an accepted signup, or on a team roster.

    Accepted means APPROVED or CONFIRMED. rsvp, pending_approval,
    waitlisted, tentative, rejected and cancelled signups do not count.
    Rostered means a member or the captain of a team in the event's
    tournament.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return False
    # nocache: a player just rejected or removed must lose access at once.
    if (
        EventSignup.objects.nocache()
        .filter(event=event, user=user, status__in=REGISTERED_SIGNUP_STATUSES)
        .exists()
    ):
        return True
    if event.tournament_id is None:
        return False
    return (
        Team.objects.nocache()
        .filter(tournament_id=event.tournament_id)
        .filter(models.Q(members=user) | models.Q(captain=user))
        .exists()
    )
