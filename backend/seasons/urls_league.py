from django.urls import path

from seasons.views.seasons import league_seasons
from seasons.views.settings import league_season_settings

urlpatterns = [
    path("", league_seasons),
    path("settings/", league_season_settings),
]
