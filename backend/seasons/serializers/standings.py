from datetime import datetime
from typing import Any

from seasons.engine.types import Row
from seasons.models import Season, SeasonTeam
from seasons.serializers.match import team_slim
from seasons.services.standings import division_standings


def _row(row: Row, team: SeasonTeam) -> dict[str, Any]:
    return {
        "rank": row.rank,
        "team": team_slim(team),
        "withdrawn": row.withdrawn,
        "played": row.played,
        "wins": row.wins,
        "draws": row.draws,
        "losses": row.losses,
        "game_wins": row.game_wins,
        "game_losses": row.game_losses,
        "game_diff": row.game_diff,
        "points": row.points,
        "byes": row.byes,
        "tiebreak": {name: float(value) for name, value in row.tiebreak.items()},
    }


def standings_payload(season: Season, now: datetime) -> dict[str, Any]:
    divisions = list(season.divisions.order_by("order", "pk"))
    tables = {d.pk: division_standings(season, d, now) for d in divisions}
    ids = {row.team_id for rows in tables.values() for row in rows}
    teams = SeasonTeam.objects.in_bulk(ids)
    return {
        "divisions": [
            {
                "division_id": d.pk,
                "rows": [_row(row, teams[row.team_id]) for row in tables[d.pk]],
            }
            for d in divisions
        ]
    }
