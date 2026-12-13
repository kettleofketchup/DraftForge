from org.models import Organization
from tournament.models import Tournament


def tournament_organization(
    tournament: Tournament | None, *, fresh: bool = False
) -> Organization | None:
    """League's org, else the latest source event's org; matches owning_organization."""
    if tournament is None:
        return None
    if tournament.league and tournament.league.organization:
        return tournament.league.organization
    events = tournament.source_event.select_related("organization").order_by(
        "-scheduled_at", "pk"
    )
    event = (events.nocache() if fresh else events).first()
    return event.organization if event else None
