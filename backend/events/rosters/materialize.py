"""Build an event's EventRoster rows from its roster_template (or the default roster)."""

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from django.db import transaction
from django.db.models import Q

from events.constants import (
    DEFAULT_ROSTER_KEY,
    DEFAULT_ROSTER_NAME,
    LINE_EXCLUDED_STATUSES,
    SeatKind,
)
from events.models import Event, EventRoster, EventRosterSeat, EventSignup
from events.rosters.schemas import RosterTemplate
from telemetry.logging import get_logger

log = get_logger(__name__)

SeatShape = tuple[str, str, str, str, bool]

# Event fields whose change re-materializes the rosters.
ROSTER_SOURCE_FIELDS: frozenset[str] = frozenset({"roster_template", "max_players"})


@dataclass(frozen=True)
class DesiredRoster:
    key: str
    name: str
    order: int
    capacity: int | None
    gates: list[dict[str, Any]] = field(default_factory=list)
    seats: tuple[SeatShape, ...] = ()


def desired_rosters(event: Event) -> list[DesiredRoster]:
    if event.roster_template is None:
        return [
            DesiredRoster(
                key=DEFAULT_ROSTER_KEY,
                name=DEFAULT_ROSTER_NAME,
                order=0,
                capacity=event.max_players,
            )
        ]
    template = RosterTemplate.model_validate(event.roster_template)
    return [
        DesiredRoster(
            key=spec.key,
            name=spec.name,
            order=order,
            capacity=spec.capacity,
            gates=[gate.model_dump(mode="json") for gate in spec.gates],
            seats=tuple(
                (
                    seat.kind,
                    seat.label,
                    seat.role_id or "",
                    seat.fill_mode,
                    seat.maybe_allowed,
                )
                for seat in spec.special_seats
                for _ in range(seat.count)
            ),
        )
        for order, spec in enumerate(template.rosters)
    ]


def has_listed_signups(event: Event) -> bool:
    """Any signup still in line, or already tied to a roster."""
    return (
        EventSignup.objects.nocache()
        .filter(event=event)
        .filter(Q(roster__isnull=False) | ~Q(status__in=LINE_EXCLUDED_STATUSES))
        .exists()
    )


def _template_seats(roster: EventRoster) -> list[EventRosterSeat]:
    return list(
        EventRosterSeat.objects.nocache()
        .filter(roster=roster)
        .exclude(kind=SeatKind.HELD)
        .order_by("pk")
    )


def _seat_shape(seat: EventRosterSeat) -> SeatShape:
    return (seat.kind, seat.label, seat.role_id, seat.fill_mode, seat.maybe_allowed)


def _sync_seats(
    roster: EventRoster, wanted: tuple[SeatShape, ...], locked: bool
) -> bool:
    """Replace the template-made seats; False when the change had to be skipped."""
    current = _template_seats(roster)
    if Counter(map(_seat_shape, current)) == Counter(wanted):
        return True
    if locked or any(seat.signup_id is not None for seat in current):
        return False
    for seat in current:
        seat.delete()
    for kind, label, role_id, fill_mode, maybe_allowed in wanted:
        EventRosterSeat.objects.create(
            roster=roster,
            kind=kind,
            label=label,
            role_id=role_id,
            fill_mode=fill_mode,
            maybe_allowed=maybe_allowed,
        )
    return True


def _update_roster(roster: EventRoster, spec: DesiredRoster) -> None:
    values = {
        "name": spec.name,
        "order": spec.order,
        "capacity": spec.capacity,
        "gates": spec.gates,
    }
    changed = [name for name, value in values.items() if getattr(roster, name) != value]
    if not changed:
        return
    for name in changed:
        setattr(roster, name, values[name])
    roster.save(update_fields=[*changed, "updated_at"])


def _removable(roster: EventRoster, locked: bool) -> bool:
    if locked:
        return False
    return (
        not roster.seats.nocache()
        .filter(Q(kind=SeatKind.HELD) | Q(signup__isnull=False))
        .exists()
    )


@transaction.atomic
def materialize_rosters(event: Event) -> list[EventRoster]:
    """Sync the event's rosters with its template.

    Name, order, capacity and gates always follow the template. Adding or
    removing rosters and changing template seats happen only on the first build
    or while the event has no listed signups; otherwise they are skipped and
    logged. Held seats are staff data and never touched.
    """
    desired = desired_rosters(event)
    existing = {
        roster.key: roster
        for roster in EventRoster.objects.nocache().filter(event=event)
    }
    # A first build has nothing to disturb, so it is never skipped.
    locked = bool(existing) and has_listed_signups(event)
    skipped: dict[str, list[str]] = {"added": [], "removed": [], "seats": []}

    for spec in desired:
        roster = existing.get(spec.key)
        if roster is None:
            if locked:
                skipped["added"].append(spec.key)
                continue
            roster = EventRoster.objects.create(
                event=event,
                key=spec.key,
                name=spec.name,
                order=spec.order,
                capacity=spec.capacity,
                gates=spec.gates,
            )
        else:
            _update_roster(roster, spec)
        if not _sync_seats(roster, spec.seats, locked):
            skipped["seats"].append(spec.key)

    wanted_keys = {spec.key for spec in desired}
    for key, roster in existing.items():
        if key in wanted_keys:
            continue
        if _removable(roster, locked):
            roster.delete()
        else:
            skipped["removed"].append(key)

    if any(skipped.values()):
        log.info(
            "roster_sync_skipped",
            system="events",
            subsystem="rosters",
            event_id=event.pk,
            added=skipped["added"],
            removed=skipped["removed"],
            seats=skipped["seats"],
        )
    return list(EventRoster.objects.nocache().filter(event=event))


def ensure_rosters(event: Event) -> list[EventRoster]:
    """The event's rosters, materializing them for events made outside the usual paths."""
    rosters = list(EventRoster.objects.nocache().filter(event=event))
    return rosters or materialize_rosters(event)
