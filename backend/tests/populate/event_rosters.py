"""Rosters for every populated event, matching a migrated database."""

from events.models import Event
from events.rosters.backfill import backfill_event_rosters


def populate_event_rosters(force: bool = False) -> None:
    filled = backfill_event_rosters(Event.objects.all())
    print(f"Materialized rosters for {filled} events")
