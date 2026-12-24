from django.urls import path

from seasons.views.settings import league_season_settings

urlpatterns = [
    path("settings/", league_season_settings),
]
