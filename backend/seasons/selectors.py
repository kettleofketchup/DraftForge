from datetime import datetime

from django.db.models import Count, Exists, OuterRef, Q, QuerySet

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
TERMINAL_STATUSES: frozenset[str] = frozenset(
    {SeasonStatus.COMPLETED, SeasonStatus.CANCELLED}
)
ACTIVE_TEAM_STATUSES: frozenset[str] = frozenset(
    {TeamStatus.PENDING, TeamStatus.APPROVED}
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


def visible_teams(
    season: Season, user_id: int | None, *, staff: bool
) -> QuerySet[SeasonTeam]:
    teams = SeasonTeam.objects.filter(season=season)
    if staff:
        return teams
    visible = public_team_q()
    if user_id is not None:
        visible |= Q(captain_id=user_id) | Q(
            Exists(
                SeasonTeamMember.objects.filter(
                    team=OuterRef("pk"), user_id=user_id, active=True
                )
            )
        )
    return teams.filter(visible)


def shown_roster_reason(team: SeasonTeam) -> str | None:
    if team.status == TeamStatus.WITHDRAWN:
        return LeftReason.TEAM_WITHDRAWN
    if team.status == TeamStatus.REJECTED:
        return LeftReason.TEAM_REJECTED
    return None
