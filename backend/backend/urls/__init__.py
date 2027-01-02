from django.contrib import admin
from django.urls import include, path
from django.views.generic.base import RedirectView
from rest_framework import routers
from social_django import views as social_views

from app import views_main as app_views
from app.views.ssr import EventSSRView
from common.utils import isTestEnvironment
from draft.views.team_api import DraftRoundView, DraftView
from events.signups.views_records import OrgSignupLedgerView, OrgSignupRecordsView
from events.views import fire_event_task, get_event_task_schedule
from league.ssr import LeagueSSRView
from league.views import LeagueView
from league.views_admin_team import (
    add_league_admin,
    add_league_member,
    add_league_staff,
    remove_league_admin,
    remove_league_staff,
)
from lobby.bot_access.views import BotAccessRefreshView, BotAccessView
from org.api_tokens.views import (
    org_api_limits,
    org_api_tokens,
    org_api_usage,
    org_mmr_sync,
    revoke_org_api_token,
)
from org.discord_sync.views import MembershipSyncReconcileView, MembershipSyncView
from org.mmr_requests.urls import league_urlpatterns as mmr_league_urlpatterns
from org.mmr_requests.urls import org_urlpatterns as mmr_org_urlpatterns
from org.mmr_requests.views import UserMmrSummaryView
from org.ssr import OrganizationSSRView
from org.theme.views import org_theme_view
from org.views import ClaimRequestViewSet
from org.views_admin_team import (
    add_org_admin,
    add_org_member,
    add_org_staff,
    remove_org_admin,
    remove_org_staff,
    transfer_org_ownership,
    update_org_user,
)
from org.views_features import org_features, org_promoters, remove_org_promoter
from org.views_organization import OrganizationView
from org.views_profiles import (
    delete_user_dota_profile,
    get_my_dota_profile,
    get_user_dota_profile,
    update_my_dota_profile,
    update_user_dota_profile,
    validate_member_proof,
)
from org.views_settings import org_settings_view
from steam.views_internal import (
    recalculate_mmr,
    steam_sync_state,
    store_match,
    tracked_leagues,
    update_league_stats,
)
from telemetry.logging import get_logger
from tournament.functions import create_team_from_captain
from tournament.ssr import TournamentSSRView
from tournament.views.csv_import import import_csv_org, import_csv_tournament
from tournament.views.game import GameCreateView, GameView
from tournament.views.game_lineup import (
    correct_lineup,
    lineup_history,
    lineup_revision_detail,
    lock_lineup,
)
from tournament.views.member_removal import remove_tournament_member
from tournament.views.members import add_tournament_member
from tournament.views.team import TeamCreateView, TeamView
from tournament.views.team_state import team_state_detail
from tournament.views.tournament import (
    TournamentCreateView,
    TournamentListView,
    TournamentsBasicView,
    TournamentView,
)
from user.ssr import UserSSRView
from user.views_account import (
    UserCreateView,
    UserView,
    bulk_users,
    current_user,
    steam_account_id_lookup,
)
from user.views_avatar import refresh_all_avatars
from user.views_profile import profile_update
from user.views_search import search_users
from user.views_steam_verification import steam_verification

log = get_logger(__name__)

router = routers.DefaultRouter()
router.register(r"users", UserView, "users")
router.register(r"tournaments", TournamentView, "tournaments")

router.register(r"teams", TeamView, "teams")
router.register(
    r"drafts",
    DraftView,
    "drafts",
)
router.register(
    r"draftrounds",
    DraftRoundView,
    "draftrounds",
)
router.register(r"games", GameView, "games")

router.register(r"organizations", OrganizationView, basename="organization")
router.register(r"leagues", LeagueView, basename="league")
router.register(r"claim-requests", ClaimRequestViewSet, basename="claim-request")

router.register(r"tournaments-basic", TournamentsBasicView, "tournaments-basic")
router.register(r"tournaments-list", TournamentListView, "tournaments-list")
urlpatterns = [
    path("done/", RedirectView.as_view(url="http://localhost:5173")),
    path("", app_views.home),
    path("admin/", admin.site.urls),
    path("email-sent/", app_views.validation_sent),
    path("login/", app_views.home),
    path("logout/", app_views.logout),
    # path("done/", app_views.done, name="done"),
    path("email/", app_views.require_email, name="require_email"),
    path("country/", app_views.require_country, name="require_country"),
    path("city/", app_views.require_city, name="require_city"),
    # Under /login/ so every proxy that already forwards it reaches the bridge.
    path(
        "login/<str:backend>/launch/",
        social_views.app_launch,
        name="social_app_launch",
    ),
    path("", include("social_django.urls")),
    # User search (must be before router to avoid conflict with UserView)
    path("api/users/search/", search_users, name="search_users"),
    path("api/users/bulk/", bulk_users, name="bulk_users"),
    path(
        "api/users/steam-account-id/<int:steam_account_id>/",
        steam_account_id_lookup,
        name="steam_account_id_lookup",
    ),
    path(
        "api/users/<int:pk>/mmrs/",
        UserMmrSummaryView.as_view(),
        name="user-mmr-summary",
    ),
    path(
        "api/users/<int:pk>/steam-verification/",
        steam_verification,
        name="user_steam_verification",
    ),
    # User profile (see backend/user/urls.py)
    path("api/users/", include("user.urls")),
    path("api/", include(router.urls)),
    path("api/current_user", current_user),
    path("api/home-stats/", app_views.home_stats, name="home_stats"),
    path("api/user/register", UserCreateView.as_view()),
    path("api/tournament/register", TournamentCreateView.as_view()),
    path("api/team/register", TeamCreateView.as_view()),
    path(
        "api/team-states/<uuid:state_id>/",
        team_state_detail,
        name="team_state_detail",
    ),
    path("api/game/register", GameCreateView.as_view()),
    path("api/game/<int:game_id>/lineup/lock/", lock_lineup, name="game_lineup_lock"),
    path(
        "api/game/<int:game_id>/lineup/correct/",
        correct_lineup,
        name="game_lineup_correct",
    ),
    path(
        "api/game/<int:game_id>/lineup/history/",
        lineup_history,
        name="game_lineup_history",
    ),
    path(
        "api/game/<int:game_id>/lineup/revisions/<uuid:revision_id>/",
        lineup_revision_detail,
        name="game_lineup_revision",
    ),
    path("api/logout", app_views.logout),
    path(
        "api/tournaments/create-team-from-captain",
        create_team_from_captain,
        name="create-team-from-captain",
    ),
    path("api/avatars/refresh/", refresh_all_avatars, name="refresh-avatars"),
    path("api/profile_update", profile_update, name="profile_update"),
    path("api/steam/", include("steam.urls")),
    path("api/bracket/", include("bracket.urls")),
    path("api/discord/", include("discordbot.urls")),
    path("api/events/", include("events.urls")),
    path("api/surveys/", include("surveys.urls")),
    path("api/seasons/", include("seasons.urls")),
    path("api/internal/surveys/", include("surveys.internal_urls")),
    path("api/internal/seasons/", include("seasons.internal_urls")),
    path("api/mmr-requests/", include("org.mmr_requests.urls")),
    # Hero and team draft endpoints
    path("", include("draft.urls")),
    # dota_lobby in-game lobby for a game (lobby app)
    path("api/games/<int:game_pk>/lobby/", include("lobby.urls")),
    # Admin Team Management - Organization
    path(
        "api/organizations/<int:org_id>/admins/",
        add_org_admin,
        name="add_org_admin",
    ),
    path(
        "api/organizations/<int:org_id>/admins/<int:user_id>/",
        remove_org_admin,
        name="remove_org_admin",
    ),
    path(
        "api/organizations/<int:org_id>/staff/",
        add_org_staff,
        name="add_org_staff",
    ),
    path(
        "api/organizations/<int:org_id>/staff/<int:user_id>/",
        remove_org_staff,
        name="remove_org_staff",
    ),
    path(
        "api/organizations/<int:org_id>/transfer-ownership/",
        transfer_org_ownership,
        name="transfer_org_ownership",
    ),
    path(
        "api/organizations/<int:org_id>/discord-membership-sync/",
        MembershipSyncView.as_view(),
        name="org-discord-membership-sync",
    ),
    path(
        "api/organizations/<int:org_id>/discord-membership-sync/reconcile/",
        MembershipSyncReconcileView.as_view(),
        name="org-discord-membership-sync-reconcile",
    ),
    path(
        "api/organizations/<int:org_id>/features/",
        org_features,
        name="org-features",
    ),
    path(
        "api/organizations/<int:org_id>/api-connections/",
        include("org.api_connections.urls"),
    ),
    path(
        "api/organizations/<int:org_id>/api-tokens/",
        org_api_tokens,
        name="org-api-tokens",
    ),
    path(
        "api/organizations/<int:org_id>/api-tokens/usage/",
        org_api_usage,
        name="org-api-usage",
    ),
    path(
        "api/organizations/<int:org_id>/api-tokens/<int:token_id>/",
        revoke_org_api_token,
        name="org-api-token-revoke",
    ),
    path(
        "api/organizations/<int:org_id>/api-limits/",
        org_api_limits,
        name="org-api-limits",
    ),
    path(
        "api/organizations/<int:org_id>/mmr-sync/",
        org_mmr_sync,
        name="org-mmr-sync",
    ),
    path(
        "api/organizations/<int:org_id>/settings/",
        org_settings_view,
        name="org-settings",
    ),
    path(
        "api/organizations/<int:org_id>/theme/",
        org_theme_view,
        name="org-theme",
    ),
    path(
        "api/organizations/<int:org_id>/signup-records/",
        OrgSignupRecordsView.as_view(),
        name="org-signup-records",
    ),
    path(
        "api/organizations/<int:org_id>/signup-ledger/",
        OrgSignupLedgerView.as_view(),
        name="org-signup-ledger",
    ),
    path(
        "api/organizations/<int:org_id>/promoters/",
        org_promoters,
        name="org-promoters",
    ),
    path(
        "api/organizations/<int:org_id>/promoters/<int:user_id>/",
        remove_org_promoter,
        name="org-promoter-remove",
    ),
    path(
        "api/organizations/<int:org_id>/contributions/",
        include("org.contributions.urls"),
    ),
    path(
        "api/organizations/<int:org_id>/standing/",
        include("org.standing.urls"),
    ),
    path(
        "api/organizations/<int:org_id>/conduct/",
        include("org.conduct.urls"),
    ),
    path(
        "api/organizations/<int:org_id>/",
        include("org.restrictions.urls"),
    ),
    path(
        "api/organizations/<int:org_id>/leadership/",
        include("org.leadership.urls"),
    ),
    path(
        "api/organizations/<int:org_id>/promotion/",
        include("org.promotion.urls"),
    ),
    path(
        "api/organizations/<int:org_id>/integration/",
        include("org.integration.urls"),
    ),
    path(
        "api/organizations/<int:org_id>/mmr-requests/",
        include(mmr_org_urlpatterns),
    ),
    path(
        "api/leagues/<int:league_id>/mmr-requests/",
        include(mmr_league_urlpatterns),
    ),
    path("api/leagues/<int:league_id>/seasons/", include("seasons.urls_league")),
    # League admin team
    path(
        "api/leagues/<int:league_id>/admins/",
        add_league_admin,
        name="add_league_admin",
    ),
    path(
        "api/leagues/<int:league_id>/admins/<int:user_id>/",
        remove_league_admin,
        name="remove_league_admin",
    ),
    path(
        "api/leagues/<int:league_id>/staff/",
        add_league_staff,
        name="add_league_staff",
    ),
    path(
        "api/leagues/<int:league_id>/staff/<int:user_id>/",
        remove_league_staff,
        name="remove_league_staff",
    ),
    path(
        "api/leagues/<int:league_id>/bot-access/",
        BotAccessView.as_view(),
        name="league_bot_access",
    ),
    path(
        "api/leagues/<int:league_id>/bot-access/refresh/",
        BotAccessRefreshView.as_view(),
        name="league_bot_access_refresh",
    ),
    # CSV Import
    path(
        "api/organizations/<int:org_id>/import-csv/",
        import_csv_org,
        name="import_csv_org",
    ),
    path(
        "api/tournaments/<int:tournament_id>/import-csv/",
        import_csv_tournament,
        name="import_csv_tournament",
    ),
    # Org user update
    path(
        "api/organizations/<int:org_id>/users/<int:org_user_id>/",
        update_org_user,
        name="update_org_user",
    ),
    # Dota profiles (self + staff)
    path(
        "api/organizations/<int:org_id>/my-dota-profile/",
        get_my_dota_profile,
        name="my-dota-profile",
    ),
    path(
        "api/organizations/<int:org_id>/my-dota-profile/update/",
        update_my_dota_profile,
        name="update-my-dota-profile",
    ),
    path(
        "api/organizations/<int:org_id>/users/<int:user_pk>/dota-profile/",
        get_user_dota_profile,
        name="user-dota-profile",
    ),
    path(
        "api/organizations/<int:org_id>/users/<int:user_pk>/dota-profile/update/",
        update_user_dota_profile,
        name="update-user-dota-profile",
    ),
    path(
        "api/organizations/<int:org_id>/users/<int:user_pk>/dota-profile/delete/",
        delete_user_dota_profile,
        name="delete-user-dota-profile",
    ),
    path(
        "api/organizations/<int:org_id>/members/<int:user_pk>/proof/",
        validate_member_proof,
        name="validate-member-proof",
    ),
    # Member management
    path(
        "api/organizations/<int:org_id>/members/",
        add_org_member,
        name="add_org_member",
    ),
    path(
        "api/leagues/<int:league_id>/members/",
        add_league_member,
        name="add_league_member",
    ),
    path(
        "api/tournaments/<int:tournament_id>/members/",
        add_tournament_member,
        name="add_tournament_member",
    ),
    path(
        "api/tournaments/<int:tournament_id>/members/<int:user_id>/",
        remove_tournament_member,
        name="remove_tournament_member",
    ),
    # SSR endpoints — lightweight public data for meta tags and skeletons
    path(
        "api/tournaments/<int:pk>/ssr/",
        TournamentSSRView.as_view(),
        name="tournament_ssr",
    ),
    path(
        "api/organizations/<int:pk>/ssr/",
        OrganizationSSRView.as_view(),
        name="organization_ssr",
    ),
    path("api/leagues/<int:pk>/ssr/", LeagueSSRView.as_view(), name="league_ssr"),
    path("api/events/<int:pk>/ssr/", EventSSRView.as_view(), name="event_ssr"),
    path("api/users/<int:pk>/ssr/", UserSSRView.as_view(), name="user_ssr"),
]

# Event task schedule
urlpatterns += [
    path(
        "api/events/<int:event_id>/task-schedule/",
        get_event_task_schedule,
        name="event_task_schedule",
    ),
    path(
        "api/events/<int:event_id>/task-schedule/<str:task_name>/fire/",
        fire_event_task,
        name="fire_event_task",
    ),
]

# Internal API — celery workers and Discord bot (token auth via X-Internal-Token)
urlpatterns += [path("", include("backend.urls.internal"))]

# Internal API — Discord bot signup-flow callbacks (bot → backend HTTP wrappers)
urlpatterns += [
    path("api/internal/discord/", include("discordbot.internal_urls")),
]

# Internal API — dota_lobby lobbies: Celery task endpoints and the webhook receiver
urlpatterns += [
    path("api/internal/lobbies/", include("lobby.internal_urls")),
]

# Internal API — leadership review DM planning (worker → backend)
urlpatterns += [
    path("api/internal/leadership/", include("org.leadership.internal_urls")),
]

# Internal API — Steam sync endpoints
urlpatterns += [
    path("api/internal/steam/sync-state/<int:league_id>/", steam_sync_state),
    path("api/internal/steam/store-match/", store_match),
    path("api/internal/steam/tracked-leagues/", tracked_leagues),
    path(
        "api/internal/steam/update-league-stats/<int:league_id>/", update_league_stats
    ),
    path("api/internal/steam/recalculate-mmr/<int:user_id>/", recalculate_mmr),
]

log.debug(
    "test_environ_check", system="api", subsystem="routing", is_test=isTestEnvironment()
)
if isTestEnvironment():
    log.debug("test_urls_added", system="api", subsystem="routing")
    urlpatterns += [
        path("api/tests/", include("tests.urls")),
    ]

urlpatterns += [
    path("api/internal/ops-notices/", include("opsnotices.internal_urls")),
    path("api/internal/notifications/", include("notifications.internal_urls")),
]

urlpatterns += [
    path("api/internal/org-api-sync/", include("org.api_connections.internal_urls")),
    path("api/internal/mmr-requests/", include("org.mmr_requests.internal_urls")),
]

urlpatterns += [path("", include("opsnotices.urls"))]
