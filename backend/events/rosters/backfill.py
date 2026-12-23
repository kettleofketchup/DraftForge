"""Give events without rosters a roster and map their signups' status to a placement.

Same mapping as migration 0057_rosters_data, for rows written outside the
migration (test populate today; the placement engine's own backfill later).
"""

from django.db import transaction
from django.db.models import OuterRef, QuerySet, Subquery

from events.constants import (
    SEAT_HOLDING_STATUSES,
    Commitment,
    RosterPlacement,
    SignupStatus,
)
from events.models import Event, EventRoster, EventSignup
from events.rosters.materialize import materialize_rosters


@transaction.atomic
def backfill_event_rosters(events: QuerySet[Event]) -> int:
    """Materialize rosters for events that have none; returns how many were filled."""
    missing = list(events.nocache().filter(rosters__isnull=True).order_by("pk"))
    for event in missing:
        materialize_rosters(event)
    if not missing:
        return 0
    first_roster = Subquery(
        EventRoster.objects.nocache()
        .filter(event_id=OuterRef("event_id"))
        .order_by("order", "pk")
        .values("pk")[:1]
    )
    unplaced = EventSignup.objects.nocache().filter(
        event__in=missing, roster__isnull=True
    )
    unplaced.filter(status__in=SEAT_HOLDING_STATUSES).update(
        roster=first_roster, placement=RosterPlacement.MAIN, fill_tier=None
    )
    unplaced.filter(status=SignupStatus.WAITLISTED).update(
        roster=first_roster, placement=RosterPlacement.FILL, fill_tier=0
    )
    unplaced.filter(status=SignupStatus.TENTATIVE).update(
        placement=RosterPlacement.NONE, commitment=Commitment.MAYBE
    )
    return len(missing)
