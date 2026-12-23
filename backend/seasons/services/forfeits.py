from seasons.engine.standings import sweep_wins
from seasons.models import SeasonMatch, SeasonTeam
from seasons.models.choices import MatchStatus

FORFEIT_FIELDS: list[str] = [
    "status",
    "forfeit_by",
    "double_forfeit",
    "winner",
    "team_a_wins",
    "team_b_wins",
    "reported_games",
    "reported_by_team",
    "report_response",
    "report_dispute_reason",
]


def clear_report(match: SeasonMatch) -> None:
    match.reported_games = None
    match.reported_by_team = None
    match.report_response = ""
    match.report_dispute_reason = ""


def apply_forfeit(match: SeasonMatch, team: SeasonTeam, *, save: bool = True) -> None:
    sweep = sweep_wins(match.best_of)
    team_is_a = match.team_a_id == team.pk
    match.status = MatchStatus.FORFEIT
    match.forfeit_by = team
    match.double_forfeit = False
    match.winner_id = match.team_b_id if team_is_a else match.team_a_id
    match.team_a_wins = 0 if team_is_a else sweep
    match.team_b_wins = sweep if team_is_a else 0
    clear_report(match)
    if save:
        match.save(update_fields=FORFEIT_FIELDS)
