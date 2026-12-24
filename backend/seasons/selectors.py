from datetime import datetime

from django.db.models import Count, Q, QuerySet

from league.models import League
from seasons.models import LeagueSeasonSettings, Season, SeasonTeam, SeasonTeamMember
from seasons.models.choices import LeftReason, SeasonStatus, TeamStatus

LOCKED_STATUSES: frozenset[str] = frozenset(
    {
        SeasonStatus.REGULAR_SEASON,
        SeasonStatus.PLAYOFFS,
        SeasonStatus.COMPLETED,
        SeasonStatus.CANCELLED,
    }
)


def seasons_enabled(league: League) -> bool:
    return LeagueSeasonSettings.objects.filter(
        league_id=league.pk, enabled=True
    ).exists()


def roster_locked(season: Season, now: datetime) -> bool:
    if season.status in LOCKED_STATUSES:
        return True
    return season.roster_lock_at is not None and now >= season.roster_lock_at


def public_team_q(prefix: str = "") -> Q:
    return Q(**{f"{prefix}status": TeamStatus.APPROVED}) | Q(
        **{
            f"{prefix}status": TeamStatus.WITHDRAWN,
            f"{prefix}approved_at__isnull": False,
        }
    )


def with_team_count(queryset: QuerySet[Season]) -> QuerySet[Season]:
    return queryset.annotate(
        team_count=Count("teams", filter=public_team_q("teams__"), distinct=True)
    )


def roster_at_withdrawal(team: SeasonTeam) -> QuerySet[SeasonTeamMember]:
    return SeasonTeamMember.objects.filter(
        team=team, left_reason=LeftReason.TEAM_WITHDRAWN
    )
