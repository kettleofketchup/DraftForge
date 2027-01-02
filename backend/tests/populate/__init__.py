"""
Test Database Population Package

This package contains modular functions for populating the test database.
Each module focuses on a specific domain:
- organizations: Organization and league setup
- users: User population (mock and real)
- tournaments: Tournament population
- steam: Steam match data population
- bracket: Bracket-specific test scenarios
- demo: Demo tournaments for video recording

Usage:
    from tests.populate import populate_all
    populate_all(force=True)

Or import specific functions:
    from tests.populate import populate_users, populate_tournaments
"""

import io
import sys
import time

from rich.console import Console

from tests.helpers.tournament_config import populate_test_tournaments
from tests.populate.activity import populate_activity_bracket_data
from tests.populate.auth_matrix import populate_auth_matrix_data
from tests.populate.avatars import populate_committed_avatars

# Re-export commonly used functions for backwards compatibility
from tests.populate.bracket import (
    populate_bracket_linking_scenario,
    populate_bracket_unset_winner_tournament,
)
from tests.populate.constants import (
    DTX_LEAGUE_NAME,
    DTX_ORG_NAME,
    DTX_STEAM_LEAGUE_ID,
    MOCK_USERNAMES,
    TEST_LEAGUE_NAME,
    TEST_ORG_NAME,
    TEST_STEAM_LEAGUE_ID,
    TOURNAMENT_USERS,
)
from tests.populate.csv_import import populate_csv_import_data
from tests.populate.demo import populate_demo_tournaments
from tests.populate.discord_permissions import populate_discord_permissions_data
from tests.populate.discord_server_management import (
    populate_discord_server_management_data,
)
from tests.populate.dota_lobby import populate_dota_lobby_data
from tests.populate.eligibility_ui import populate_eligibility_ui_data
from tests.populate.event_rosters import populate_event_rosters
from tests.populate.events import populate_events_data
from tests.populate.game_org_mmr import populate_game_org_mmr_data
from tests.populate.league_stats import (
    populate_league_stats_data,
    populate_league_stats_showcase,
)
from tests.populate.members_only_signups import populate_members_only_signups_data
from tests.populate.mmr_requests import populate_mmr_requests_data
from tests.populate.mmr_sync import populate_mmr_sync_data
from tests.populate.notifications import populate_notifications_data
from tests.populate.on_behalf_signups import populate_on_behalf_signups_data
from tests.populate.org_api_connections import populate_org_api_connections_data
from tests.populate.org_delete import populate_org_delete
from tests.populate.org_features import populate_org_features_data
from tests.populate.org_navigation import populate_org_navigation_data
from tests.populate.org_promotion_credit import populate_org_promotion_credit_data
from tests.populate.org_theme import populate_org_theme_data
from tests.populate.organizations import (
    populate_discord_name_sync_users,
    populate_organizations_and_leagues,
)
from tests.populate.proof_requirements import populate_proof_requirements_data
from tests.populate.roster_config import populate_roster_config_data
from tests.populate.rsvp_restrictions import populate_rsvp_restrictions_data
from tests.populate.seasons import populate_seasons_data
from tests.populate.shuffle_tie import populate_shuffle_tie_data
from tests.populate.signup_delivery import populate_signup_delivery
from tests.populate.signup_history import populate_signup_history_data
from tests.populate.signup_refusals import populate_signup_refusals_data
from tests.populate.staff_placement import populate_staff_placement_data
from tests.populate.steam import populate_steam_matches
from tests.populate.surveys import populate_surveys_data
from tests.populate.team_history import populate_team_history_data
from tests.populate.tournament_discovery import populate_tournament_discovery
from tests.populate.tournaments import populate_real_tournament_38, populate_tournaments
from tests.populate.user_edit import populate_user_edit_data
from tests.populate.users import populate_test_auth_users, populate_users
from tests.populate.utils import (
    REAL_TOURNAMENT_USERS,
    create_user,
    ensure_league_user,
    ensure_org_user,
    flush_redis_cache,
    generate_mock_discord_members,
    get_or_create_demo_user,
    test_user_to_dict,
)


def populate_all(force: bool = False) -> None:
    """
    Run all population functions in the correct order.

    Args:
        force: If True, recreate data even if it exists
    """
    steps = [
        ("Organizations & Leagues", populate_organizations_and_leagues),
        ("Org Delete Data", populate_org_delete),
        ("Users", populate_users),
        ("Test Auth Users", populate_test_auth_users),
        ("Tournaments", populate_tournaments),
        ("Steam Matches", populate_steam_matches),
        ("Test Tournaments", populate_test_tournaments),
        ("Bracket Linking", populate_bracket_linking_scenario),
        ("Real Tournament 38", populate_real_tournament_38),
        ("Bracket Unset Winner", populate_bracket_unset_winner_tournament),
        ("CSV Import Data", populate_csv_import_data),
        ("User Edit Data", populate_user_edit_data),
        ("Shuffle Tie Data", populate_shuffle_tie_data),
        ("Events Data", populate_events_data),
        # Auth Matrix runs after every other isolated-org populate so its
        # auto-incremented org pk lands on 8 (matching AUTH_MATRIX_ORG.pk).
        ("Auth Matrix Data", populate_auth_matrix_data),
        ("Demo Tournaments", populate_demo_tournaments),
        ("League Stats Data", populate_league_stats_data),
        ("League Stats Showcase", populate_league_stats_showcase),
        ("Org Features Data", populate_org_features_data),
        # Dota Lobby takes auto-incremented org/league pks, so it must not
        # shift the pks the steps above expect.
        ("Dota Lobby Data", populate_dota_lobby_data),
        # Explicit pks (orgs/leagues 30-32, tournaments 900-906) would
        # bump the auto-increment counters the steps above rely on.
        ("Tournament Discovery Data", populate_tournament_discovery),
        # After every pk-sensitive step: these users take auto-incremented pks.
        ("Discord Name Sync Users", populate_discord_name_sync_users),
        ("Discord Avatars", populate_committed_avatars),
        # Late: their explicit pks (org/league 50, users
        # 8000-8007; org 60, users 9000-9006) bump the auto-increment
        # counters every step above relies on.
        ("Game Org MMR Data", populate_game_org_mmr_data),
        ("Signup History Data", populate_signup_history_data),
        # Explicit pks (org/league 70, users 9100-9102), after Signup History.
        ("Discord Permission Badges Data", populate_discord_permissions_data),
        ("Discord Server Management Data", populate_discord_server_management_data),
        # Its tournament (explicit pk 950) brings auto-pk teams, games and
        # matches, so it goes after every pk-sensitive step.
        ("Activity Bracket Data", populate_activity_bracket_data),
        # Explicit pks (org/league 60, users 8200-8205), after Game Org MMR.
        ("MMR Requests Data", populate_mmr_requests_data),
        # Explicit pks (orgs 55-56, users 8100-8104), after Game Org MMR.
        ("MMR Sync API Data", populate_mmr_sync_data),
        # Explicit pks (orgs 57-58, users 8300-8307), after MMR Sync.
        ("Org API Connections Data", populate_org_api_connections_data),
        # Explicit pks (orgs 63-64, users 9600-9603).
        ("Org Promotion Credit Data", populate_org_promotion_credit_data),
        ("Signup Delivery Data", populate_signup_delivery),
        ("Organization Navigation Data", populate_org_navigation_data),
        # Explicit pks (org 91, users 9650-9655), after every auto-pk step.
        ("Signup Refusals Data", populate_signup_refusals_data),
        # Explicit pks (org 96, users 9660-9661), after every auto-pk step.
        ("Members-Only Signups Data", populate_members_only_signups_data),
        # Explicit pks (org 97, users 9670-9672), after every auto-pk step.
        ("Staff Placement Data", populate_staff_placement_data),
        ("On-Behalf Signups Data", populate_on_behalf_signups_data),
        # Explicit pks (org 103, user 9720), after every auto-pk step.
        ("Roster Config Data", populate_roster_config_data),
        # Explicit pks (org 95, users 9900-9903), after every auto-pk step.
        ("Eligibility UI Data", populate_eligibility_ui_data),
        # Explicit pks (org 93, users 9700-9702), after every auto-pk step.
        ("RSVP Restrictions Data", populate_rsvp_restrictions_data),
        # Explicit pks (org 98, users 9960-9963), after every auto-pk step.
        ("Proof Requirements Data", populate_proof_requirements_data),
        # Explicit pks (orgs 104-106, users 9730-9731), after every auto-pk step.
        ("Organization Theme Data", populate_org_theme_data),
        # Explicit pks (orgs 1200-1221, users 12000+), after every auto-pk step.
        ("Survey Data", populate_surveys_data),
        # Explicit pks (orgs 1300-1304, leagues 1300-1309, users 13000-13249).
        ("Season Data", populate_seasons_data),
        # Fixed departed-user pks 9500-9501, after every pk-sensitive step.
        ("Team History Data", populate_team_history_data),
        # Auto-pk org and user, after every pk-sensitive step.
        ("Notification Policy Data", populate_notifications_data),
        # Last: every event above gets its default roster and mapped placements.
        ("Event Rosters", populate_event_rosters),
    ]

    console = Console()
    total = len(steps)
    console.print(f"\n[bold]Populating test database ({total} steps)[/bold]\n")

    results = []
    overall_start = time.time()

    for i, (name, fn) in enumerate(steps, 1):
        console.print(f"  [dim][{i}/{total}][/dim] [blue]{name}[/blue]...", end=" ")
        start = time.time()
        # Capture stdout from populate functions to keep output clean
        old_stdout = sys.stdout
        sys.stdout = io.StringIO()
        try:
            fn(force)
        finally:
            sys.stdout = old_stdout
        elapsed = time.time() - start
        console.print(f"[green]{elapsed:.1f}s[/green]")
        results.append((name, elapsed))

    overall = time.time() - overall_start
    console.print(
        f"\n[bold green]All {total} steps completed in {overall:.1f}s[/bold green]\n"
    )


__all__ = [
    # Main entry point
    "populate_all",
    "populate_activity_bracket_data",
    "populate_event_rosters",
    # Population functions
    "populate_organizations_and_leagues",
    "populate_discord_name_sync_users",
    "populate_users",
    "populate_test_auth_users",
    "populate_committed_avatars",
    "populate_tournaments",
    "populate_real_tournament_38",
    "populate_shuffle_tie_data",
    "populate_steam_matches",
    "populate_bracket_linking_scenario",
    "populate_bracket_unset_winner_tournament",
    "populate_csv_import_data",
    "populate_org_delete",
    "populate_user_edit_data",
    "populate_events_data",
    "populate_game_org_mmr_data",
    "populate_mmr_requests_data",
    "populate_mmr_sync_data",
    "populate_notifications_data",
    "populate_org_api_connections_data",
    "populate_org_promotion_credit_data",
    "populate_org_theme_data",
    "populate_signup_history_data",
    "populate_signup_refusals_data",
    "populate_members_only_signups_data",
    "populate_staff_placement_data",
    "populate_on_behalf_signups_data",
    "populate_roster_config_data",
    "populate_eligibility_ui_data",
    "populate_rsvp_restrictions_data",
    "populate_proof_requirements_data",
    "populate_team_history_data",
    "populate_signup_delivery",
    "populate_surveys_data",
    "populate_seasons_data",
    "populate_discord_permissions_data",
    "populate_discord_server_management_data",
    "populate_auth_matrix_data",
    "populate_demo_tournaments",
    "populate_league_stats_data",
    "populate_league_stats_showcase",
    "populate_org_features_data",
    "populate_org_navigation_data",
    "populate_dota_lobby_data",
    "populate_tournament_discovery",
    "populate_test_tournaments",
    # Utilities
    "create_user",
    "generate_mock_discord_members",
    "ensure_org_user",
    "ensure_league_user",
    "flush_redis_cache",
    "test_user_to_dict",
    "get_or_create_demo_user",
    "REAL_TOURNAMENT_USERS",
    # Constants
    "DTX_ORG_NAME",
    "DTX_LEAGUE_NAME",
    "DTX_STEAM_LEAGUE_ID",
    "TEST_ORG_NAME",
    "TEST_LEAGUE_NAME",
    "TEST_STEAM_LEAGUE_ID",
    "TOURNAMENT_USERS",
    "MOCK_USERNAMES",
]
