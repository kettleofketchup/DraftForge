"""Read side of the roster model: prefetch and API payloads."""

from typing import Any

from django.db.models import Prefetch

from events.models import Event, EventRoster
from events.rosters.schemas import EventRosterOut, EventRosterSeatOut


def rosters_prefetch() -> Prefetch:
    return Prefetch("rosters", queryset=EventRoster.objects.prefetch_related("seats"))


def roster_payloads(event: Event) -> list[dict[str, Any]]:
    return [
        EventRosterOut(
            id=roster.pk,
            key=roster.key,
            name=roster.name,
            order=roster.order,
            capacity=roster.capacity,
            gates=roster.gates,
            tournament=roster.tournament_id,
            seats=[
                EventRosterSeatOut(
                    id=seat.pk,
                    kind=seat.kind,
                    label=seat.label,
                    role_id=seat.role_id,
                    fill_mode=seat.fill_mode,
                    maybe_allowed=seat.maybe_allowed,
                    held_for_discord_id=seat.held_for_discord_id,
                    held_for_note=seat.held_for_note,
                    signup=seat.signup_id,
                    granted_by=seat.granted_by_id,
                    granted_at=seat.granted_at,
                )
                for seat in roster.seats.all()
            ],
        ).model_dump(mode="json")
        for roster in event.rosters.all()
    ]
