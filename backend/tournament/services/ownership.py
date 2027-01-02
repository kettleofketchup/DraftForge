from django.db.models import Q

from org.models import Organization
from tournament.models import Tournament


def own_org_q(value: object, lookup: str = "") -> Q:
    """Tournaments whose own org matches and whose league has none."""
    return Q(**{f"organization{lookup}": value}, league__organization__isnull=True)


def own_organization(tournament: Tournament | None) -> Organization | None:
    """The tournament's own org; None when unset or when its row is gone."""
    if tournament is None:
        return None
    try:
        return tournament.organization
    except Organization.DoesNotExist:
        return None


def direct_organization_id(tournament: Tournament | None) -> int | None:
    """League's org, else the tournament's own; never the source event's."""
    if tournament is None:
        return None
    if tournament.league and tournament.league.organization_id:
        return tournament.league.organization_id
    own = own_organization(tournament)
    return own.pk if own else None


def direct_organization(tournament: Tournament | None) -> Organization | None:
    """League's org, else the tournament's own; never the source event's."""
    if tournament is None:
        return None
    if tournament.league and tournament.league.organization:
        return tournament.league.organization
    return own_organization(tournament)


def tournament_organization(
    tournament: Tournament | None, *, fresh: bool = False
) -> Organization | None:
    """League's org, else the tournament's own, else the latest source event's.

    Matches owning_organization.
    """
    if tournament is None:
        return None
    direct = direct_organization(tournament)
    if direct is not None:
        return direct
    events = tournament.source_event.select_related("organization").order_by(
        "-scheduled_at", "pk"
    )
    event = (events.nocache() if fresh else events).first()
    return event.organization if event else None
