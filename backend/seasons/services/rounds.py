from datetime import datetime

from django.db.models import Max, Min

from seasons.models import Division, Season, SeasonMatch
from seasons.models.choices import MatchStage, SeasonFormat, SeasonStatus

PRE_START_STATUSES: frozenset[str] = frozenset(
    {
        SeasonStatus.DRAFT,
        SeasonStatus.REGISTRATION_OPEN,
        SeasonStatus.REGISTRATION_CLOSED,
    }
)


def _last_regular_round(season: Season, division_id: int | None = None) -> int:
    matches = SeasonMatch.objects.filter(season=season, stage=MatchStage.REGULAR)
    if division_id is not None:
        matches = matches.filter(division_id=division_id)
    return matches.aggregate(top=Max("round"))["top"] or 0


def division_current_round(season: Season, division: Division, now: datetime) -> int:
    last = _last_regular_round(season, division.pk)
    if (
        last == 0
        or season.status != SeasonStatus.REGULAR_SEASON
        or season.format == SeasonFormat.SWISS
    ):
        return last
    opened = (
        SeasonMatch.objects.filter(division=division, stage=MatchStage.REGULAR)
        .values("round")
        .annotate(first=Min("default_slot_at"))
        .filter(first__lte=now)
        .aggregate(top=Max("round"))["top"]
    )
    return max(1, opened or 0)


def season_current_round(season: Season, now: datetime) -> int | None:
    if season.status in PRE_START_STATUSES:
        return None
    rounds = [
        division_current_round(season, division, now)
        for division in season.divisions.all()
    ]
    top = max(rounds, default=0)
    return top or None


def total_regular_rounds(season: Season) -> int | None:
    if season.status in PRE_START_STATUSES:
        return None
    last = _last_regular_round(season)
    if last == 0:
        return None
    if season.format == SeasonFormat.SWISS:
        return season.swiss_rounds
    return last
