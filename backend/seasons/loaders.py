from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.request import Request

from seasons.models import Division, Season
from seasons.models.choices import SeasonStatus
from seasons.permissions import can_manage
from seasons.selectors import seasons_enabled, with_team_count


def load_season(request: Request, sid: int, *, for_write: bool = False) -> Season:
    season = get_object_or_404(
        with_team_count(Season.objects.select_related("league")), pk=sid
    )
    if season.status == SeasonStatus.DRAFT and not can_manage(
        request.user, season.league
    ):
        raise Http404
    if for_write and not seasons_enabled(season.league):
        raise Http404
    return season


def load_division(season: Season, did: int) -> Division:
    return get_object_or_404(Division, pk=did, season_id=season.pk)
