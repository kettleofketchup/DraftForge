from django.urls import path

from seasons.views.discord import (
    league_discord_channels,
    league_discord_permission_checks,
    league_discord_roles,
)
from seasons.views.notifications import league_notification_options
from seasons.views.seasons import league_seasons
from seasons.views.settings import league_season_settings
from seasons.views.templates import league_template, league_templates

urlpatterns = [
    path("", league_seasons),
    path("settings/", league_season_settings),
    path("notification-options/", league_notification_options),
    path("discord/channels/", league_discord_channels),
    path("discord/roles/", league_discord_roles),
    path("discord/permission-checks/", league_discord_permission_checks),
    path("templates/", league_templates),
    path("templates/<int:template_id>/", league_template),
]
