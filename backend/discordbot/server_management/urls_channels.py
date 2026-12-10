from django.urls import path

from discordbot.server_management import views_team_channels as views

urlpatterns = [
    path(
        "tournaments/<int:pk>/discord-channels/",
        views.tournament_discord_channels,
        name="discord-tournament-channels",
    ),
    path(
        "tournaments/<int:pk>/discord-channels/move/",
        views.tournament_discord_channels_move,
        name="discord-tournament-channels-move",
    ),
    path(
        "events/<int:pk>/discord-channels/",
        views.event_discord_channels,
        name="discord-event-channels",
    ),
    path(
        "events/<int:pk>/discord-channels/move/",
        views.event_discord_channels_move,
        name="discord-event-channels-move",
    ),
    path(
        "discord-jobs/<uuid:job_id>/",
        views.discord_job_status,
        name="discord-job-status",
    ),
]
