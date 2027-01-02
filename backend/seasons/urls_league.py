from django.urls import path

from seasons.views.seasons import league_seasons
from seasons.views.settings import league_season_settings
from seasons.views.templates import league_template, league_templates

urlpatterns = [
    path("", league_seasons),
    path("settings/", league_season_settings),
    path("templates/", league_templates),
    path("templates/<int:template_id>/", league_template),
]
