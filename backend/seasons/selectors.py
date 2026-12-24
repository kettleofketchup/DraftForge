from league.models import League
from seasons.models import LeagueSeasonSettings


def seasons_enabled(league: League) -> bool:
    return LeagueSeasonSettings.objects.filter(
        league_id=league.pk, enabled=True
    ).exists()
