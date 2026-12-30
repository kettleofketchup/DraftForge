from django.urls import include, path

from seasons.test_views import demo_step, reset_season
from surveys.test_views import reset_survey

from .herodraft_configuration_scenarios import configuration_scenario
from .steam_lookup_stub import reset_steam_friend_id_check_user, steam_lookup_stub
from .test_auth import (
    bulk_rsvp_for_event,
    create_claim_request,
    create_claimable_user,
    generate_events,
    get_tournament_by_key,
    get_user_org_membership,
    kill_draft_websocket,
    login_admin,
    login_as_discord_id,
    login_as_user,
    login_auth_matrix_league_admin,
    login_auth_matrix_league_staff,
    login_auth_matrix_org_admin,
    login_auth_matrix_org_member,
    login_auth_matrix_org_owner,
    login_auth_matrix_org_promoter,
    login_auth_matrix_org_staff,
    login_event_league_staff,
    login_league_admin,
    login_league_staff,
    login_org_admin,
    login_org_member,
    login_org_staff,
    login_staff,
    login_user,
    login_user_claimer,
    reset_events_data,
    reset_events_demo,
    reset_org_admin_team,
    reset_tournament_by_key,
    sync_discord_events_test,
)
from .test_bracket import force_mismatched_winning_team
from .test_csv import reset_csv_import
from .test_demo import generate_demo_bracket, get_demo_tournament, reset_demo_tournament
from .test_discord import seed_discord_members
from .test_discord_activity import discord_activity_setup
from .test_discord_permissions import (
    discord_permissions_data,
    reset_discord_permissions,
    set_discord_permission_scenario,
)
from .test_dota_lobby import (
    dota_lobby_data,
    dota_lobby_game_lobby,
    dota_lobby_sim_proxy,
    dota_lobby_simulator,
    login_dota_lobby,
    reset_dota_lobby,
    seed_dota_lobby_row,
)
from .test_eligibility_ui import eligibility_ui_data, reset_eligibility_ui
from .test_events_data import events_data
from .test_events_discord import (
    discord_status,
    send_test_notification,
    set_org_user_approved_mmr,
    simulate_discord_signup,
    verify_discord_messages,
)
from .test_game_org_mmr import game_org_mmr_approve_setup, game_org_mmr_data
from .test_health import healthz
from .test_herodraft import (
    force_herodraft_timeout,
    get_herodraft_by_key,
    reset_herodraft,
    warp_herodraft_round,
)
from .test_members_only_signups import reset_members_only_signups
from .test_mmr_requests import mmr_requests_data, mmr_requests_reset
from .test_mmr_sync import login_mmr_sync, reset_mmr_sync
from .test_on_behalf_signups import reset_on_behalf_signups
from .test_org_api_connections import (
    drive_org_api_connections,
    login_org_api_connections,
    org_api_connections_state,
    reset_org_api_connections,
    seed_org_api_promotion_backlog,
)
from .test_org_features import (
    login_org_features,
    observe_discord_membership,
    org_features_data,
    repair_discord_membership,
    reset_org_features,
)
from .test_org_navigation import org_navigation_data, reset_org_navigation
from .test_org_promotion_credit import (
    age_org_promotion_credit,
    login_org_promotion_credit,
    reset_org_promotion_credit,
    state_org_promotion_credit,
)
from .test_org_theme_fixture import org_theme_data, reset_org_theme
from .test_proof_requirements import (
    proof_requirements_data,
    reset_proof_requirements,
)
from .test_roster_config import reset_roster_config
from .test_rsvp_restrictions import reset_rsvp_restrictions, rsvp_restrictions_data
from .test_signup_friend_id_fixture import signup_friend_id_setup
from .test_signup_history import reset_signup_history, signup_history_data
from .test_signup_records import reset_signup_records, signup_records_data
from .test_signup_records_export import (
    reset_signup_records_export,
    signup_records_export_data,
)
from .test_signup_refusals import reset_signup_refusals, signup_refusals_data
from .test_signup_windows import reset_signup_windows
from .test_staff_placement import reset_staff_placement
from .test_steam import create_test_match
from .test_team_history import reset_team_history, team_history_data
from .test_teamdraft import expire_draft_clock, stale_draft_heartbeat

urlpatterns = [
    path("surveys/reset/", reset_survey, name="test-surveys-reset"),
    path("seasons/reset/", reset_season, name="test-seasons-reset"),
    path("seasons/demo-step/", demo_step, name="test-seasons-demo-step"),
    path("steam-lookup-stub/", steam_lookup_stub, name="test-steam-lookup-stub"),
    path(
        "steam-friend-id-check/reset/",
        reset_steam_friend_id_check_user,
        name="test-steam-friend-id-check-reset",
    ),
    path("discord-server-management/", include("tests.test_discord_server_management")),
    path("org-navigation/data/", org_navigation_data, name="test-org-navigation-data"),
    path(
        "org-navigation/reset/", reset_org_navigation, name="test-org-navigation-reset"
    ),
    path(
        "discord-membership-sync/repair/",
        repair_discord_membership,
        name="test-discord-membership-repair",
    ),
    path(
        "discord-membership-sync/observe/",
        observe_discord_membership,
        name="test-discord-membership-observe",
    ),
    path(
        "herodraft-configuration/scenario/",
        configuration_scenario,
        name="herodraft-configuration-scenario",
    ),
    path(
        "login-admin/",
        login_admin,
        name="login-admin",
    ),
    path(
        "login-staff/",
        login_staff,
        name="login-staff",
    ),
    path(
        "login-user/",
        login_user,
        name="login-user",
    ),
    # User Claimer: For testing claim/merge flow (has same Steam ID as claimable_profile)
    path(
        "login-user-claimer/",
        login_user_claimer,
        name="login-user-claimer",
    ),
    # Org Admin
    path(
        "login-org-admin/",
        login_org_admin,
        name="login-org-admin",
    ),
    # Org Staff
    path(
        "login-org-staff/",
        login_org_staff,
        name="login-org-staff",
    ),
    # Org Member (in org.users, no admin/staff role)
    path(
        "login-org-member/",
        login_org_member,
        name="login-org-member",
    ),
    # League Admin
    path(
        "login-league-admin/",
        login_league_admin,
        name="login-league-admin",
    ),
    # League Staff
    path(
        "login-league-staff/",
        login_league_staff,
        name="login-league-staff",
    ),
    # Event-only League Staff (staff of league 7, never of org 7)
    path(
        "login-event-league-staff/",
        login_event_league_staff,
        name="login-event-league-staff",
    ),
    # Auth-matrix role logins — isolated org/league for the role-context
    # matrix in frontend/tests/playwright/e2e/auth/.
    path(
        "login-auth-matrix-org-owner/",
        login_auth_matrix_org_owner,
        name="login-auth-matrix-org-owner",
    ),
    path(
        "login-auth-matrix-org-admin/",
        login_auth_matrix_org_admin,
        name="login-auth-matrix-org-admin",
    ),
    path(
        "login-auth-matrix-org-staff/",
        login_auth_matrix_org_staff,
        name="login-auth-matrix-org-staff",
    ),
    path(
        "login-auth-matrix-org-member/",
        login_auth_matrix_org_member,
        name="login-auth-matrix-org-member",
    ),
    path(
        "login-auth-matrix-org-promoter/",
        login_auth_matrix_org_promoter,
        name="login-auth-matrix-org-promoter",
    ),
    path(
        "login-auth-matrix-league-admin/",
        login_auth_matrix_league_admin,
        name="login-auth-matrix-league-admin",
    ),
    path(
        "login-auth-matrix-league-staff/",
        login_auth_matrix_league_staff,
        name="login-auth-matrix-league-staff",
    ),
    # dota_lobby E2E users (tests.data.dota_lobby.LOBBY_ROLE_USERS)
    path(
        "login-dota-lobby/<str:role>/",
        login_dota_lobby,
        name="test-login-dota-lobby",
    ),
    # Org locked features E2E users (tests.data.org_features.ORG_FEATURES_ROLE_USERS)
    path(
        "login-org-features/<str:role>/",
        login_org_features,
        name="test-login-org-features",
    ),
    # MMR sync API E2E users (tests.data.mmr_sync.MMR_SYNC_ROLE_USERS)
    path(
        "login-mmr-sync/<str:role>/",
        login_mmr_sync,
        name="test-login-mmr-sync",
    ),
    # Org API connections E2E users (tests.data.org_api_connections)
    path(
        "login-org-api-connections/<str:role>/",
        login_org_api_connections,
        name="test-login-org-api-connections",
    ),
    path(
        "login-as/",
        login_as_user,
        name="login-as-user",
    ),
    path(
        "login-as-discord/",
        login_as_discord_id,
        name="test-login-as-discord",
    ),
    path(
        "tournament-by-key/<str:key>/",
        get_tournament_by_key,
        name="tournament-by-key",
    ),
    path(
        "reset-tournament/<str:key>/",
        reset_tournament_by_key,
        name="test-reset-tournament",
    ),
    path(
        "user/<int:user_pk>/org-membership/",
        get_user_org_membership,
        name="test-user-org-membership",
    ),
    path(
        "org/<int:org_pk>/reset-admin-team/",
        reset_org_admin_team,
        name="test-reset-org-admin-team",
    ),
    path(
        "org/<int:org_pk>/user/<int:user_pk>/set-approved-mmr/",
        set_org_user_approved_mmr,
        name="test-set-org-user-approved-mmr",
    ),
    path(
        "create-claimable-user/",
        create_claimable_user,
        name="test-create-claimable-user",
    ),
    path(
        "create-claim-request/",
        create_claim_request,
        name="test-create-claim-request",
    ),
    path(
        "create-match/",
        create_test_match,
        name="create-test-match",
    ),
    path(
        "herodraft/<int:draft_pk>/force-timeout/",
        force_herodraft_timeout,
        name="test-herodraft-force-timeout",
    ),
    path(
        "herodraft/<int:draft_pk>/reset/",
        reset_herodraft,
        name="test-herodraft-reset",
    ),
    path(
        "herodraft/<int:draft_pk>/warp/",
        warp_herodraft_round,
        name="test-herodraft-warp",
    ),
    path(
        "herodraft-by-key/<str:key>/",
        get_herodraft_by_key,
        name="test-herodraft-by-key",
    ),
    path(
        "draft/<int:draft_pk>/expire-clock/",
        expire_draft_clock,
        name="test-draft-expire-clock",
    ),
    path(
        "draft/<int:draft_pk>/stale-heartbeat/",
        stale_draft_heartbeat,
        name="test-draft-stale-heartbeat",
    ),
    # Team draft WebSocket testing
    path(
        "kill-draft-ws/<int:draft_id>/",
        kill_draft_websocket,
        name="test-draft-kill-ws",
    ),
    # CSV import reset
    path(
        "csv-import/reset/",
        reset_csv_import,
        name="test-csv-import-reset",
    ),
    # Discord member cache seeding
    path(
        "discord/<int:org_id>/seed-members/",
        seed_discord_members,
        name="test-seed-discord-members",
    ),
    path("events/data/", events_data, name="test-events-data"),
    path(
        "events/signup-friend-id/setup/",
        signup_friend_id_setup,
        name="test-signup-friend-id-setup",
    ),
    # Discord Activity launch staged against the TEST-stack Discord fake
    path(
        "discord-activity/setup/",
        discord_activity_setup,
        name="test-discord-activity-setup",
    ),
    # Events reset (preserves fixtures for E2E tests)
    path(
        "events/reset/",
        reset_events_data,
        name="reset-events",
    ),
    # Events demo reset (wipes everything for clean demo recording)
    path(
        "events/demo-reset/",
        reset_events_demo,
        name="reset-events-demo",
    ),
    # Events generation trigger (synchronous)
    path(
        "events/generate/",
        generate_events,
        name="generate-events",
    ),
    # Events bulk RSVP
    path(
        "events/<int:event_pk>/bulk-rsvp/",
        bulk_rsvp_for_event,
        name="bulk-rsvp",
    ),
    # Discord events sync (synchronous trigger)
    path(
        "events/sync-discord/",
        sync_discord_events_test,
        name="sync-discord-events",
    ),
    # Discord event lifecycle (simulate signup, verify messages, bot reactions)
    path("discord/status/", discord_status, name="test-discord-status"),
    path(
        "events/<int:event_pk>/discord-signup/",
        simulate_discord_signup,
        name="simulate-discord-signup",
    ),
    path(
        "events/<int:event_pk>/discord-verify/",
        verify_discord_messages,
        name="verify-discord-messages",
    ),
    path(
        "events/<int:event_pk>/send-notification/",
        send_test_notification,
        name="send-test-notification",
    ),
    # Demo tournament endpoints (for video recording)
    # More specific paths first to avoid <str:key> catching them
    path(
        "demo/bracket/<int:tournament_pk>/generate/",
        generate_demo_bracket,
        name="test-demo-bracket-generate",
    ),
    path(
        "demo/<str:key>/reset/",
        reset_demo_tournament,
        name="test-demo-reset",
    ),
    path(
        "demo/<str:key>/",
        get_demo_tournament,
        name="test-demo-get",
    ),
    # dota_lobby E2E data and the simulated dota_lobby (test_dota_lobby.py)
    path("dota-lobby/data/", dota_lobby_data, name="test-dota-lobby-data"),
    path("dota-lobby/reset/", reset_dota_lobby, name="test-dota-lobby-reset"),
    path(
        "dota-lobby/games/<int:game_pk>/lobby/",
        dota_lobby_game_lobby,
        name="test-dota-lobby-game-lobby",
    ),
    path(
        "dota-lobby/games/<int:game_pk>/lobby/seed/",
        seed_dota_lobby_row,
        name="test-dota-lobby-seed-lobby",
    ),
    path(
        "dota-lobby/simulator/",
        dota_lobby_simulator,
        name="test-dota-lobby-simulator",
    ),
    path(
        "dota-lobby-sim/<path:path>",
        dota_lobby_sim_proxy,
        name="test-dota-lobby-sim",
    ),
    # Org locked features E2E data (test_org_features.py)
    path("org-features/data/", org_features_data, name="test-org-features-data"),
    path("org-features/reset/", reset_org_features, name="test-org-features-reset"),
    path("mmr-sync/reset/", reset_mmr_sync, name="test-mmr-sync-reset"),
    path(
        "org-api-connections/reset/",
        reset_org_api_connections,
        name="test-org-api-connections-reset",
    ),
    path(
        "org-api-connections/drive/",
        drive_org_api_connections,
        name="test-org-api-connections-drive",
    ),
    path(
        "org-api-connections/state/",
        org_api_connections_state,
        name="test-org-api-connections-state",
    ),
    path(
        "org-api-connections/promotion-backlog/",
        seed_org_api_promotion_backlog,
        name="test-org-api-connections-promotion-backlog",
    ),
    path("game-org-mmr/data/", game_org_mmr_data, name="test-game-org-mmr-data"),
    path(
        "game-org-mmr/approve-setup/",
        game_org_mmr_approve_setup,
        name="test-game-org-mmr-approve-setup",
    ),
    path("mmr-requests/data/", mmr_requests_data, name="test-mmr-requests-data"),
    path("mmr-requests/reset/", mmr_requests_reset, name="test-mmr-requests-reset"),
    path(
        "signup-history/data/",
        signup_history_data,
        name="test-signup-history-data",
    ),
    path(
        "signup-history/reset/",
        reset_signup_history,
        name="test-signup-history-reset",
    ),
    path("org-theme/data/", org_theme_data, name="test-org-theme-data"),
    path("org-theme/reset/", reset_org_theme, name="test-org-theme-reset"),
    path(
        "proof-requirements/data/",
        proof_requirements_data,
        name="test-proof-requirements-data",
    ),
    path(
        "proof-requirements/reset/",
        reset_proof_requirements,
        name="test-proof-requirements-reset",
    ),
    path(
        "rsvp-restrictions/data/",
        rsvp_restrictions_data,
        name="test-rsvp-restrictions-data",
    ),
    path(
        "rsvp-restrictions/reset/",
        reset_rsvp_restrictions,
        name="test-rsvp-restrictions-reset",
    ),
    path(
        "members-only-signups/reset/",
        reset_members_only_signups,
        name="test-members-only-signups-reset",
    ),
    path(
        "staff-placement/reset/",
        reset_staff_placement,
        name="test-staff-placement-reset",
    ),
    path(
        "on-behalf-signups/reset/",
        reset_on_behalf_signups,
        name="test-on-behalf-signups-reset",
    ),
    path(
        "roster-config/reset/",
        reset_roster_config,
        name="test-roster-config-reset",
    ),
    path(
        "eligibility-ui/data/",
        eligibility_ui_data,
        name="test-eligibility-ui-data",
    ),
    path(
        "eligibility-ui/reset/",
        reset_eligibility_ui,
        name="test-eligibility-ui-reset",
    ),
    path(
        "signup-refusals/data/",
        signup_refusals_data,
        name="test-signup-refusals-data",
    ),
    path(
        "signup-refusals/reset/",
        reset_signup_refusals,
        name="test-signup-refusals-reset",
    ),
    path(
        "signup-windows/reset/",
        reset_signup_windows,
        name="test-signup-windows-reset",
    ),
    path(
        "team-history/<str:key>/",
        team_history_data,
        name="test-team-history-data",
    ),
    path(
        "team-history/<str:key>/reset/",
        reset_team_history,
        name="test-team-history-reset",
    ),
    path("signup-records/data/", signup_records_data, name="test-signup-records-data"),
    path(
        "signup-records/reset/", reset_signup_records, name="test-signup-records-reset"
    ),
    path(
        "signup-records-export/data/",
        signup_records_export_data,
        name="test-signup-records-export-data",
    ),
    path(
        "signup-records-export/reset/",
        reset_signup_records_export,
        name="test-signup-records-export-reset",
    ),
    path(
        "discord-permissions/data/",
        discord_permissions_data,
        name="test-discord-permissions-data",
    ),
    path(
        "discord-permissions/reset/",
        reset_discord_permissions,
        name="test-discord-permissions-reset",
    ),
    path(
        "discord-permissions/scenario/",
        set_discord_permission_scenario,
        name="test-discord-permissions-scenario",
    ),
    path("healthz/", healthz, name="test-healthz"),
    # Bracket scenario helpers (gated on TEST=true)
    path(
        "bracket/force-mismatched-winning-team/",
        force_mismatched_winning_team,
        name="test-bracket-force-mismatched-winning-team",
    ),
    path(
        "login-org-promotion-credit/<str:role>/",
        login_org_promotion_credit,
        name="login-org-promotion-credit",
    ),
    path(
        "org-promotion-credit/reset/",
        reset_org_promotion_credit,
        name="org-promotion-credit-reset",
    ),
    path(
        "org-promotion-credit/state/",
        state_org_promotion_credit,
        name="org-promotion-credit-state",
    ),
    path(
        "org-promotion-credit/age/",
        age_org_promotion_credit,
        name="org-promotion-credit-age",
    ),
]
