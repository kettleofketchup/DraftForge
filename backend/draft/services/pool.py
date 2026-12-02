"""Who is still draftable in a tournament, from ids alone.

Shared by ``Draft.users_remaining``, the prefetched live list and checkpoint
capture so every path applies the same exclusions. Never loads the
Tournament row.
"""

from collections.abc import Iterable

from django.db.models import QuerySet

from app.models import CustomUser
from tournament.models import Team


def _tournament_users(tournament_id: int, *, using: str) -> QuerySet[CustomUser]:
    return (
        CustomUser.objects.using(using).nocache().filter(tournaments__pk=tournament_id)
    )


def locked_user_ids(tournament_id: int, *, using: str) -> QuerySet[CustomUser]:
    """Members of teams whose captain is missing or outside the tournament's users."""
    teams = Team.objects.using(using).nocache().filter(tournament_id=tournament_id)
    eligible = teams.filter(
        captain_id__in=_tournament_users(tournament_id, using=using).values("pk")
    )
    ineligible = teams.exclude(pk__in=eligible.values("pk"))
    return (
        CustomUser.objects.using(using)
        .nocache()
        .filter(teams_as_member__in=ineligible)
        .values("pk")
    )


def remaining_pool_queryset(
    tournament_id: int,
    *,
    using: str,
    picked_ids: Iterable[int],
    captain_ids: Iterable[int],
) -> QuerySet[CustomUser]:
    excluded = set(picked_ids) | set(captain_ids)
    return (
        _tournament_users(tournament_id, using=using)
        .exclude(id__in=excluded)
        .exclude(id__in=locked_user_ids(tournament_id, using=using))
        .exclude(teams_as_member__tournament_id=tournament_id)
        .exclude(teams_as_dropin__tournament_id=tournament_id)
        .exclude(teams_as_left__tournament_id=tournament_id)
        .distinct()
    )
