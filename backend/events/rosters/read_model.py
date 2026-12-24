"""Who is on which roster list, for staff tooling and the ready check."""

from datetime import datetime

from django.db.models import Count, Q, QuerySet
from pydantic import BaseModel

from events.constants import SEAT_HOLDING_STATUSES, RosterPlacement, SignupStatus
from events.models import Event, EventRosterSeat, EventSignup
from events.rosters.placement import event_rosters, roster_capacity
from events.signups.line import HELD_PLACEMENTS
from org.standing import api as standing
from org.standing.cache import StandingCache


class RosterEntry(BaseModel):
    signup: int
    user: int
    status: str
    commitment: str
    fill_tier: int | None
    placement_locked: bool
    forced: bool
    priority_role_id: str
    line_seq: int | None
    signed_up_at: datetime | None
    placed_at: datetime | None
    in_special_seat: bool


class RosterListView(BaseModel):
    id: int
    key: str
    name: str
    capacity: int | None
    special_seats: int
    general_capacity: int | None
    open_seats: int | None
    main: list[RosterEntry]
    fill: list[RosterEntry]


class RosterView(BaseModel):
    rosters: list[RosterListView]
    awaiting_sort: list[RosterEntry]
    out_of_range: list[RosterEntry]


def _entry(signup: EventSignup) -> RosterEntry:
    return RosterEntry(
        signup=signup.pk,
        user=signup.user_id,
        status=signup.status,
        commitment=signup.commitment,
        fill_tier=signup.fill_tier,
        placement_locked=signup.placement_locked,
        forced=signup.forced,
        priority_role_id=signup.priority_role_id,
        line_seq=signup.line_seq,
        signed_up_at=signup.signed_up_at,
        placed_at=signup.placed_at,
        in_special_seat=getattr(signup, "in_special_seat", False),
    )


def roster_view(event: Event) -> RosterView:
    """Seating follows status (see placement); held lists follow placement."""
    rosters = event_rosters(event)
    first_pk = rosters[0].pk
    specials = dict(
        EventRosterSeat.objects.nocache()
        .filter(roster__event=event)
        .values("roster_id")
        .annotate(n=Count("pk"))
        .values_list("roster_id", "n")
    )
    rows = list(
        EventSignup.objects.nocache()
        .filter(event=event)
        .filter(Q(status__in=SEAT_HOLDING_STATUSES) | Q(status=SignupStatus.WAITLISTED))
        .annotate(
            in_special_seat=Count("roster_seat", filter=Q(roster_seat__isnull=False))
        )
        .in_line_order()
    )
    held = [r for r in rows if r.status == SignupStatus.WAITLISTED]
    held = [r for r in held if r.placement in HELD_PLACEMENTS]
    fill_rows = [
        r
        for r in rows
        if r.status == SignupStatus.WAITLISTED and r.placement not in HELD_PLACEMENTS
    ]
    fill_rows = sorted(
        standing.promotion_order(event, fill_rows, cache=StandingCache()),
        key=lambda r: r.fill_tier or 0,
    )

    def on(row: EventSignup, roster_pk: int) -> bool:
        return (row.roster_id or first_pk) == roster_pk

    views: list[RosterListView] = []
    for roster in rosters:
        main = [
            r for r in rows if r.status in SEAT_HOLDING_STATUSES and on(r, roster.pk)
        ]
        capacity = roster_capacity(event, roster, roster.pk == first_pk)
        n_special = specials.get(roster.pk, 0)
        general = None if capacity is None else max(0, capacity - n_special)
        in_general = sum(1 for r in main if not r.in_special_seat)
        views.append(
            RosterListView(
                id=roster.pk,
                key=roster.key,
                name=roster.name,
                capacity=capacity,
                special_seats=n_special,
                general_capacity=general,
                open_seats=None if general is None else max(0, general - in_general),
                main=[_entry(r) for r in main],
                fill=[_entry(r) for r in fill_rows if on(r, roster.pk)],
            )
        )
    return RosterView(
        rosters=views,
        awaiting_sort=[
            _entry(r) for r in held if r.placement == RosterPlacement.AWAITING_SORT
        ],
        out_of_range=[
            _entry(r) for r in held if r.placement == RosterPlacement.OUT_OF_RANGE
        ],
    )


def ready_check_population(event: Event) -> QuerySet[EventSignup]:
    """Seated members plus those awaiting sort; never out of range."""
    return (
        EventSignup.objects.nocache()
        .filter(event=event)
        .filter(
            Q(status__in=SEAT_HOLDING_STATUSES)
            | Q(
                status=SignupStatus.WAITLISTED,
                placement=RosterPlacement.AWAITING_SORT,
            )
        )
        .exclude(placement=RosterPlacement.OUT_OF_RANGE)
    )
