from datetime import datetime

from django.db.models import Q

from seasons.engine.standings import compute_standings
from seasons.engine.types import MatchIn, Row, TeamIn
from seasons.models import Division, Season, SeasonMatch, SeasonTeam
from seasons.models.choices import MatchStage, TeamStatus
from seasons.services.rounds import division_current_round


def regular_matches(division: Division) -> list[SeasonMatch]:
    return list(SeasonMatch.objects.filter(division=division, stage=MatchStage.REGULAR))


def standings_teams(division: Division, matches: list[SeasonMatch]) -> list[SeasonTeam]:
    played = {m.team_a_id for m in matches} | {m.team_b_id for m in matches}
    played.discard(None)
    return list(
        SeasonTeam.objects.filter(division=division).filter(
            Q(status=TeamStatus.APPROVED)
            | Q(status=TeamStatus.WITHDRAWN, pk__in=played)
        )
    )


def match_input(match: SeasonMatch) -> MatchIn:
    assert match.team_a_id is not None
    return MatchIn(
        round=match.round,
        stage=match.stage,
        status=match.status,
        team_a=match.team_a_id,
        team_b=match.team_b_id,
        a_wins=match.team_a_wins,
        b_wins=match.team_b_wins,
        winner=match.winner_id,
        forfeit_by=match.forfeit_by_id,
        double_forfeit=match.double_forfeit,
        best_of=match.best_of,
    )


def division_standings(
    season: Season,
    division: Division,
    now: datetime,
    *,
    current_round: int | None = None,
) -> list[Row]:
    matches = regular_matches(division)
    teams = standings_teams(division, matches)
    if current_round is None:
        current_round = division_current_round(season, division, now)
    return compute_standings(
        [
            TeamIn(id=t.pk, withdrawn=t.status == TeamStatus.WITHDRAWN, seed=t.seed)
            for t in teams
        ],
        [match_input(m) for m in matches],
        points_model=season.points_model,
        tiebreakers=list(season.tiebreakers),
        format=season.format,
        current_round=current_round,
        season_pk=season.pk,
    )
