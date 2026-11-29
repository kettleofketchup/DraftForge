from django.urls import path

from .activity import activity_session
from .activity_config import activity_config
from .activity_views import activity_drafts, activity_views
from .server_management.views import (
    server_management_categories,
    server_management_category,
    server_management_category_include,
    server_management_config,
    server_management_reset,
    server_management_roles,
    server_management_sync,
)
from .server_management.views_checks import server_management_checks
from .server_management.views_team_channels import (
    discord_job_status,
    event_discord_channels,
    event_discord_channels_move,
    tournament_discord_channels,
    tournament_discord_channels_move,
)
from .services.channels import get_discord_channels
from .services.install import (
    check_discord_bot_status,
    discord_install_callback,
    discord_install_link,
)
from .services.permissions import organization_permission_checks
from .services.roles import get_discord_roles
from .services.users import (
    get_discord_members,
    get_discord_voice_channel_activity,
    get_organization_discord_members,
    refresh_discord_members,
    search_discord_members,
)
from .views import discord_interactions

urlpatterns = [
    path(
        "organizations/<int:pk>/permission-checks/",
        organization_permission_checks,
        name="discord-permission-checks",
    ),
    path("activity/config/", activity_config, name="discord-activity-config"),
    path("activity/session/", activity_session, name="discord-activity-session"),
    path("activity/drafts/", activity_drafts, name="discord-activity-drafts"),
    path("activity/views/", activity_views, name="discord-activity-views"),
    path(
        "get_discord_activity/",
        get_discord_voice_channel_activity,
        name="get_discord_activity",
    ),
    path("discord-members/", get_discord_members, name="discord-members"),
    path("dtx_members", get_discord_members, name="dtx_members"),
    path(
        "organizations/<int:pk>/discord-members/",
        get_organization_discord_members,
        name="organization-discord-members",
    ),
    path("interactions/", discord_interactions, name="discord-interactions"),
    path("interactions", discord_interactions, name="discord-interactions-no-slash"),
    path(
        "search-discord-members/",
        search_discord_members,
        name="search-discord-members",
    ),
    path(
        "refresh-discord-members/",
        refresh_discord_members,
        name="refresh-discord-members",
    ),
    path(
        "organizations/<int:pk>/bot-status/",
        check_discord_bot_status,
        name="discord-bot-status",
    ),
    path(
        "organizations/<int:pk>/install-link/",
        discord_install_link,
        name="discord-install-link",
    ),
    path(
        "install/callback/",
        discord_install_callback,
        name="discord-install-callback",
    ),
    path(
        "organizations/<int:pk>/channels/",
        get_discord_channels,
        name="discord-channels",
    ),
    path(
        "organizations/<int:pk>/roles/",
        get_discord_roles,
        name="discord-roles",
    ),
    path(
        "organizations/<int:pk>/server-management/checks/",
        server_management_checks,
        name="discord-server-management-checks",
    ),
    path(
        "organizations/<int:pk>/server-management/",
        server_management_config,
        name="discord-server-management",
    ),
    path(
        "organizations/<int:pk>/server-management/roles/",
        server_management_roles,
        name="discord-server-management-roles",
    ),
    path(
        "organizations/<int:pk>/server-management/categories/",
        server_management_categories,
        name="discord-server-management-categories",
    ),
    path(
        "organizations/<int:pk>/server-management/categories/<int:cat_pk>/",
        server_management_category,
        name="discord-server-management-category",
    ),
    path(
        "organizations/<int:pk>/server-management/categories/<int:cat_pk>/include/",
        server_management_category_include,
        name="discord-server-management-category-include",
    ),
    path(
        "organizations/<int:pk>/server-management/sync/",
        server_management_sync,
        name="discord-server-management-sync",
    ),
    path(
        "organizations/<int:pk>/server-management/reset/",
        server_management_reset,
        name="discord-server-management-reset",
    ),
    path(
        "tournaments/<int:pk>/discord-channels/",
        tournament_discord_channels,
        name="discord-tournament-channels",
    ),
    path(
        "tournaments/<int:pk>/discord-channels/move/",
        tournament_discord_channels_move,
        name="discord-tournament-channels-move",
    ),
    path(
        "events/<int:pk>/discord-channels/",
        event_discord_channels,
        name="discord-event-channels",
    ),
    path(
        "events/<int:pk>/discord-channels/move/",
        event_discord_channels_move,
        name="discord-event-channels-move",
    ),
    path(
        "discord-jobs/<uuid:job_id>/",
        discord_job_status,
        name="discord-job-status",
    ),
]
