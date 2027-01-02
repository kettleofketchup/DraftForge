import ast
import dataclasses
import importlib.util
import re
import tempfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from unittest.mock import patch

from django.apps import apps
from django.conf import settings
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase

from config.installed_apps import MODEL_APPS


@dataclass(frozen=True)
class MovedSlice:
    name: str
    source_app: str
    new_app: str
    moved: frozenset[tuple[str, str]]
    retired_modules: frozenset[str]
    model_labels: frozenset[str]
    # None when no models moved or the 0.24.0 squash removed the move migration.
    move_migration: tuple[str, str] | None
    cached_labels: frozenset[str]
    # None: every import of new_app is a back-edge. A non-empty set: only these
    # modules. frozenset(): no back-edge accounting (package-only targets only);
    # re-exporting a moved name through source_app is then a violation.
    back_edge_modules: frozenset[str] | None = None


@dataclass(frozen=True)
class RetiredPaths:
    name: str
    retired_modules: frozenset[str]
    homes: dict[str, tuple[str, ...]]
    # Exact string constants allowed to name a retired module, e.g. a kept Celery task name.
    preserved_strings: frozenset[str] = dataclasses.field(default_factory=frozenset)


@dataclass(frozen=True)
class PackageLayout:
    name: str
    app: str
    packages: frozenset[str]
    # Exact root-level *.py basenames, including __init__.py.
    root_allowlist: frozenset[str]


EVENTS_SIGNUPS = RetiredPaths(
    name="events-signups",
    retired_modules=frozenset(
        {
            "events.services",
            "events.ledger",
            "events.line",
            "events.line_backfill",
            "events.overrides",
            "events.admission",
            "events.capacity",
            "events.history",
            "events.merge",
            "events.signup_window",
            "events.records",
            "events.views_records",
            "events.views_signups",
            "events.views.records",
            "events.views.signups",
        }
    ),
    homes={
        "events.services": (
            "events.signups.requirements",
            "events.signups.input",
            "events.signups.recording",
            "events.signups.reread",
            "events.signups.lifecycle",
            "events.signups.waitlist",
            "events.signups.reinstate",
            "events.signups.void",
            "events.signups.registration",
            "events.roster",
            "events.tournament_sync",
            "events.event_lifecycle",
            "events.lobby_password",
            "events.repeater",
        ),
        "events.ledger": ("events.signups.ledger",),
        "events.line": ("events.signups.line",),
        "events.line_backfill": ("events.signups.line_backfill",),
        "events.overrides": ("events.signups.overrides",),
        "events.admission": ("events.signups.admission",),
        "events.capacity": ("events.signups.capacity",),
        "events.history": ("events.signups.history",),
        "events.merge": ("events.signups.merge",),
        "events.signup_window": ("events.signups.window",),
        "events.records": ("events.signups.records",),
        "events.views_records": ("events.signups.views_records",),
        "events.views_signups": ("events.signups.views",),
        "events.views.records": ("events.signups.views_records",),
        "events.views.signups": ("events.signups.views",),
    },
)

INTERNAL_CLIENT_DOMAINS = RetiredPaths(
    name="internal-client-domains",
    retired_modules=frozenset(
        {
            "app.internal_client",
            "app.internal_client.discord",
            "app.internal_client.events",
            "app.internal_client.mmr_requests",
            "app.internal_client.ops_notices",
            "app.internal_client.org_api_sync",
            "app.internal_client.steam",
        }
    ),
    homes={
        "app.internal_client": (
            "discordbot.internal_client.discord_state",
            "events.internal_client",
            "org.internal_client.mmr_requests",
            "org.internal_client.org_api_sync",
            "opsnotices.internal_client",
            "steam.internal_client",
        ),
        "app.internal_client.discord": ("discordbot.internal_client.discord_state",),
        "app.internal_client.events": ("events.internal_client",),
        "app.internal_client.mmr_requests": ("org.internal_client.mmr_requests",),
        "app.internal_client.ops_notices": ("opsnotices.internal_client",),
        "app.internal_client.org_api_sync": ("org.internal_client.org_api_sync",),
        "app.internal_client.steam": ("steam.internal_client",),
    },
)

INTERNAL_API_SERVER = RetiredPaths(
    name="internal-api-server",
    retired_modules=frozenset(
        {
            "app.views.internal",
            "app.tests.test_internal_endpoints",
            "app.tests.test_internal_avatar_and_sweep",
        }
    ),
    homes={
        "app.views.internal": (
            "discordbot.views.internal.events",
            "discordbot.views.internal.message_log",
            "events.views.internal",
            "tournament.views.internal",
        ),
        "app.tests.test_internal_endpoints": (
            "discordbot.tests.test_internal_event_endpoints",
            "discordbot.tests.test_internal_message_log_endpoints",
            "events.tests.test_internal_endpoints",
            "draft.tests.test_hero_internal_endpoints",
        ),
        "app.tests.test_internal_avatar_and_sweep": (
            "discordbot.tests.test_internal_message_log_endpoints",
        ),
    },
)

DISCORDBOT_PACKAGES = RetiredPaths(
    name="discordbot-packages",
    retired_modules=frozenset(
        {
            "discordbot.live_messages",
            "discordbot.live_renderers",
            "discordbot.live_signals",
            "discordbot.live_worker",
            "discordbot.dm_context",
            "discordbot.dm_keys",
            "discordbot.dm_ledger",
            "discordbot.dm_types",
            "discordbot.gateway_dm",
            "discordbot.activity_auth",
            "discordbot.activity_config",
            "discordbot.activity_errors",
            "discordbot.activity_fake",
            "discordbot.activity_ids",
            "discordbot.activity_intent",
            "discordbot.activity_launch",
            "discordbot.activity_launch_gateway",
            "discordbot.activity_menu",
            "discordbot.activity_roles",
            "discordbot.activity_targets",
            "discordbot.membership_feed",
            "discordbot.membership_fetch",
            "discordbot.membership_limits",
            "discordbot.membership_schemas",
            "discordbot.membership_worker",
            "discordbot.membership_tasks",
            "discordbot.member_hint",
            "discordbot.member_transport",
            "discordbot.signup_delivery",
            "discordbot.reaction_friend_id",
            "discordbot.signup_responses",
            "discordbot.interaction_router",
            "discordbot.leadership_gateway",
        }
    ),
    homes={
        "discordbot.live_messages": ("discordbot.live.messages",),
        "discordbot.live_renderers": ("discordbot.live.renderers",),
        "discordbot.live_signals": ("discordbot.live.signals",),
        "discordbot.live_worker": ("discordbot.live.worker",),
        "discordbot.dm_context": ("discordbot.dm.context",),
        "discordbot.dm_keys": ("discordbot.dm.keys",),
        "discordbot.dm_ledger": ("discordbot.dm.ledger",),
        "discordbot.dm_types": ("discordbot.dm.types",),
        "discordbot.gateway_dm": ("discordbot.dm.gateway",),
        "discordbot.activity_auth": ("discordbot.activity.auth",),
        "discordbot.activity_config": ("discordbot.activity.config",),
        "discordbot.activity_errors": ("discordbot.activity.errors",),
        "discordbot.activity_fake": ("discordbot.activity.fake",),
        "discordbot.activity_ids": ("discordbot.activity.ids",),
        "discordbot.activity_intent": ("discordbot.activity.intent",),
        "discordbot.activity_launch": ("discordbot.activity.launch",),
        "discordbot.activity_launch_gateway": ("discordbot.activity.launch_gateway",),
        "discordbot.activity_menu": ("discordbot.activity.menu",),
        "discordbot.activity_roles": ("discordbot.activity.roles",),
        "discordbot.activity_targets": ("discordbot.activity.targets",),
        "discordbot.membership_feed": ("discordbot.membership.feed",),
        "discordbot.membership_fetch": ("discordbot.membership.fetch",),
        "discordbot.membership_limits": ("discordbot.membership.limits",),
        "discordbot.membership_schemas": ("discordbot.membership.schemas",),
        "discordbot.membership_worker": ("discordbot.membership.worker",),
        "discordbot.membership_tasks": ("discordbot.membership.tasks",),
        "discordbot.member_hint": ("discordbot.membership.hint",),
        "discordbot.member_transport": ("discordbot.membership.transport",),
        "discordbot.signup_delivery": ("discordbot.signups.delivery",),
        "discordbot.reaction_friend_id": ("discordbot.signups.friend_id",),
        "discordbot.signup_responses": (
            "notifications.interaction",
            "notifications.signup_replies",
        ),
        "discordbot.interaction_router": ("discordbot.bot.router",),
        "discordbot.leadership_gateway": ("discordbot.bot.leadership",),
    },
    preserved_strings=frozenset(
        {"discordbot.membership_tasks.dispatch_membership_sync"}
    ),
)

DISCORDBOT_PACKAGES_LAYOUT = PackageLayout(
    name="discordbot-packages",
    app="discordbot",
    packages=frozenset({"activity", "dm", "live", "membership", "signups", "bot"}),
    root_allowlist=frozenset(
        {
            "__init__.py",
            "admin.py",
            "apps.py",
            "bot_handlers.py",
            "channel_routing.py",
            "custom_ids.py",
            "delivery_types.py",
            "embeds.py",
            "export_install_schema.py",
            "http_evidence.py",
            "install_schemas.py",
            "internal_urls.py",
            "log_context.py",
            "models.py",
            "models_server_management.py",
            "payload_schema.py",
            "payloads.py",
            "rate_limit.py",
            "refusals.py",
            "schemas.py",
            "screenshot_tips.py",
            "serializers_discord_event.py",
            "tasks.py",
            "test_utils.py",
            "urls.py",
            "utils.py",
            "voice_feed.py",
        }
    ),
)

PACKAGE_LAYOUTS: tuple[PackageLayout, ...] = (DISCORDBOT_PACKAGES_LAYOUT,)


@dataclass(frozen=True)
class BackEdge:
    names: frozenset[str]
    reason: str
    type_only: frozenset[str] = frozenset()


HERO_DRAFT = MovedSlice(
    name="hero-draft",
    source_app="app",
    new_app="draft",
    moved=frozenset(
        {
            ("app.models", "HeroDraftState"),
            ("app.models", "HeroDraft"),
            ("app.models", "DraftTeam"),
            ("app.models", "HeroDraftRound"),
            ("app.models", "HeroDraftEvent"),
            ("app.consumers", "HeroDraftConsumer"),
            ("app.broadcast", "broadcast_herodraft_event"),
            ("app.broadcast", "broadcast_herodraft_state"),
            ("app.draft_state", "herodraft_state_queryset"),
            ("app.serializers", "HeroDraftRoundSerializerFull"),
            ("app.serializers", "DraftTeamSerializerFull"),
            ("app.serializers", "HERODRAFT_GUILD_NICKNAMES"),
            ("app.serializers", "HeroDraftUserSerializer"),
            ("app.serializers", "HeroDraftTeamSerializer"),
            ("app.serializers", "HeroDraftEventSerializer"),
            ("app.serializers", "HeroDraftSerializer"),
            ("app.serializers", "HeroDraftTickSerializer"),
            ("app.serializers_ssr", "HeroDraftSerializerSSR"),
            ("app.views.ssr", "HeroDraftSSRView"),
            ("app.views.internal", "list_auto_herodraft_games"),
            ("app.views.internal", "create_herodraft_for_game"),
            ("app.admin", "HeroDraftEventInline"),
            ("app.admin", "HeroDraftAdmin"),
            ("app.admin", "HeroDraftEventAdmin"),
            ("app.signals", "reset_herodraft_on_team_change"),
            ("app.signals", "_broadcast_draft_event"),
            ("app.consumers", "broadcast_herodraft_state"),
            ("app.consumers", "herodraft_state_queryset"),
            ("app.consumers", "HeroDraftSerializer"),
            ("app.broadcast", "herodraft_state_queryset"),
            ("app.views.internal", "new_herodraft_for_game"),
        }
    ),
    retired_modules=frozenset(
        {
            "app.functions.herodraft",
            "app.functions.herodraft_views",
            "app.tasks.herodraft_tick",
        }
    ),
    model_labels=frozenset(
        {"herodraft", "draftteam", "herodraftround", "herodraftevent"}
    ),
    move_migration=None,
    cached_labels=frozenset({"herodraft", "draftteam"}),
)

TEAM_DRAFT = MovedSlice(
    name="team-draft",
    source_app="app",
    new_app="draft",
    moved=frozenset(
        {
            ("app.models", "TeamDraftState"),
            ("app.models", "TimeoutAction"),
            ("app.models", "Draft"),
            ("app.models", "DraftRound"),
            ("app.models", "DraftEvent"),
            ("app.models", "DraftOptions"),
            ("app.consumers", "DraftConsumer"),
            ("app.consumers", "emit_event"),
            ("app.consumers", "team_payload"),
            ("app.consumers", "build_draft_state"),
            ("app.consumers", "TickDriver"),
            ("app.consumers", "TEAM_TICK_DRIVER"),
            ("app.consumers", "captain_conn_key"),
            ("app.consumers", "captain_is_fresh"),
            ("app.consumers", "DraftEventSerializer"),
            ("app.serializers", "DraftSerializer"),
            ("app.serializers", "TournamentSerializerDraft"),
            ("app.serializers", "DraftSerializerMMRs"),
            ("app.serializers", "DraftRoundSerializer"),
            ("app.serializers", "DraftEventSerializer"),
            ("app.views_main", "DraftView"),
            ("app.views_main", "DraftRoundView"),
            ("app.views_main", "DraftCreateView"),
            ("app.views_main", "DraftRoundCreateView"),
            ("app.views", "DraftView"),
            ("app.views", "DraftRoundView"),
            ("app.views", "DraftCreateView"),
            ("app.views", "DraftRoundCreateView"),
            ("app.permissions_org", "CanEditDraft"),
            ("app.permissions_org", "CanEditDraftRound"),
            ("app.permissions_tournament", "CanEditDraft"),
            ("app.permissions_tournament", "CanEditDraftRound"),
            ("app.functions.tournament", "generate_draft_rounds"),
            ("app.functions.tournament", "rebuild_team"),
            ("app.functions.tournament", "get_draft_style_mmrs"),
            ("app.functions.tournament", "CreateDraftRounds"),
            ("app.functions.tournament", "DraftPredictMMRSerializer"),
            ("app.functions.tournament", "_get_or_create_draft"),
            ("app.functions.tournament", "_notify_draft_started_after_commit"),
            ("app.functions.tournament", "reset_draft_teams"),
            ("app.functions.tournament", "NoEligibleCaptains"),
            ("app.functions.tournament", "TeamsReferenced"),
            ("app.functions.tournament", "DraftSerializerMMRs"),
            ("app.functions.tournament", "notify_draft_started"),
        }
    ),
    retired_modules=frozenset(
        {
            "app.functions.teamdraft",
            "app.functions.teamdraft_timeout",
            "app.functions.teamdraft_views",
            "app.functions.shuffle_draft",
            "app.functions.draft_picks",
            "app.tasks.draft_tick",
            "app.tasks.teamdraft_tick",
            "app.broadcast",
            "app.draft_state",
            "app.consumers_base",
            "app.services.draft_reset",
            "app.tests.teamdraft_fixtures",
            "app.tests.ws_helpers",
        }
    ),
    model_labels=frozenset({"draft", "draftround", "draftevent", "draftoptions"}),
    move_migration=None,
    cached_labels=frozenset({"draft", "draftoptions", "draftround"}),
)

_ORG_PERMISSION_NAMES = (
    "is_org_owner",
    "has_org_admin_access",
    "has_org_staff_access",
    "is_org_role_holder",
    "has_org_promoter_access",
    "can_view_org_members",
    "_payload_lists_user",
    "_payload_has_user",
    "org_admin_staff_from_payload",
    "can_view_org_members_from_payload",
    "IsOrgOwner",
    "IsOrgAdmin",
    "IsOrgStaff",
)

_ORG_ADMIN_TEAM_VIEWS = (
    "add_org_admin",
    "remove_org_admin",
    "add_org_staff",
    "remove_org_staff",
    "transfer_org_ownership",
    "add_org_member",
    "update_org_user",
    "_find_member",
    "_cached_guild_member",
    "_member_nick",
    "_resolve_user",
)

ORG = MovedSlice(
    name="org",
    source_app="app",
    new_app="org",
    moved=frozenset(
        {
            ("app.views_main", "OrganizationView"),
            ("app.views_main", "_feature_access"),
            ("app.views_main", "_org_viewer_access"),
            ("app.views_main", "_member_access"),
            ("app.serializers", "OrganizationSerializer"),
            ("app.serializers", "_known_timezones"),
            ("app.serializers_ssr", "OrganizationSerializerSSR"),
            ("app.views.ssr", "OrganizationSSRView"),
            *(
                (module, name)
                for module in ("app.views.admin_team", "app.views.user_search")
                for name in _ORG_ADMIN_TEAM_VIEWS
            ),
            ("app.signals", "track_org_discord_server_id"),
            ("app.signals", "reset_guild_nicknames_on_server_change"),
            ("app.models", "Organization"),
            ("app.models", "OrgLog"),
            *(
                (module, name)
                for module in ("app.permissions_org", "app.permissions_tournament")
                for name in _ORG_PERMISSION_NAMES
            ),
        }
    ),
    retired_modules=frozenset(
        {
            "app.permissions_org",
            "app.tests.test_organization",
            "app.tests.test_org_role_fields",
        }
    ),
    model_labels=frozenset({"organization", "orglog"}),
    move_migration=None,
    cached_labels=frozenset({"organization"}),
)

_LEAGUE_PERMISSION_NAMES = (
    "has_league_admin_access",
    "has_league_staff_access",
    "_is_league_member",
    "can_view_league_members",
    "can_view_league_members_from_payload",
    "IsLeagueAdmin",
    "IsLeagueStaff",
)

_LEAGUE_ADMIN_TEAM_VIEWS = (
    "add_league_admin",
    "remove_league_admin",
    "add_league_staff",
    "remove_league_staff",
    "add_league_member",
)

_LEAGUE_RETIRED_TEST_DEFS = {
    "app.tests.test_league": ("LeagueAPITest",),
    "app.tests.test_league_role_fields": ("LeagueRoleFieldsTest",),
    "app.tests.test_league_serializer": (
        "LeaguePatchSteamLeagueIdCacheTest",
        "LeaguePatchSteamLeagueIdTest",
        "LeagueUsersNameFieldsTest",
        "ValidateSteamLeagueIdTest",
    ),
    "app.tests.test_match_finalization": (
        "AgeDecayCalculationTest",
        "MatchFinalizationServiceTest",
    ),
}

LEAGUE = MovedSlice(
    name="league",
    source_app="app",
    new_app="league",
    moved=frozenset(
        {
            ("app.views_main", "LeagueView"),
            ("app.serializers", "LeagueSerializer"),
            ("app.serializers_ssr", "LeagueSerializerSSR"),
            ("app.views.ssr", "LeagueSSRView"),
            ("app.services", "LeagueMatchService"),
            ("app.services", "get_rating_system"),
            ("app.services", "EloRatingSystem"),
            ("app.services", "FixedDeltaRatingSystem"),
            ("app.services.rating", "RatingSystem"),
            ("app.services.rating", "EloRatingSystem"),
            ("app.services.rating", "FixedDeltaRatingSystem"),
            ("app.services.rating", "get_rating_system"),
            ("app.services.match_finalization", "LeagueMatchService"),
            ("app.models", "League"),
            ("app.models", "LeagueRating"),
            ("app.models", "LeagueMatch"),
            ("app.models", "LeagueMatchParticipant"),
            ("app.models", "LeagueLog"),
            *(
                (module, name)
                for module in ("app.views.admin_team", "app.views.user_search")
                for name in _LEAGUE_ADMIN_TEAM_VIEWS
            ),
            *(
                ("app.permissions_tournament", name)
                for name in _LEAGUE_PERMISSION_NAMES
            ),
            *(
                (module, name)
                for module, names in _LEAGUE_RETIRED_TEST_DEFS.items()
                for name in names
            ),
        }
    ),
    retired_modules=frozenset(
        {
            "app.services.rating",
            "app.services.match_finalization",
            "app.tests.test_league",
            "app.tests.test_league_role_fields",
            "app.tests.test_league_serializer",
            "app.tests.test_match_finalization",
            "app.tests.test_league_rating",
        }
    ),
    model_labels=frozenset(
        {"league", "leaguerating", "leaguematch", "leaguematchparticipant", "leaguelog"}
    ),
    move_migration=None,
    cached_labels=frozenset({"league"}),
)

_TOURNAMENT_PERMISSION_NAMES = (
    "can_edit_tournament",
    "can_create_team",
    "_league_change_error",
    "check_tournament_league_change",
    "can_manage_game",
    "CanEditTournament",
    "CanEditTeam",
    "CanManageGame",
    "IsTournamentStaff",
    "has_event_staff_access",
    "check_lobby_steam_league_id",
    "_lobby_league_error",
)

_TOURNAMENT_CLIENT_NAMES = (
    "create_herodraft_for_game",
    "get_auto_herodraft_games",
    "get_match_participants",
    "get_tournament_for_task",
    "get_tournament_participants",
)

_TOURNAMENT_SCHEMA_NAMES = (
    "TournamentParticipantSchema",
    "TournamentTaskSchema",
    "GameWithoutHeroDraftSchema",
    "AutoHeroDraftGameSchema",
)

_TOURNAMENT_SERIALIZER_NAMES = (
    "tournament_organization",
    "_serialize_users_with_mmr",
    "serialize_user_with_mmr",
    "TEAM_USER_INDEX",
    "TEAM_MMR_MAPS",
    "TEAM_ROSTER_FIELDS",
    "TeamUserIndex",
    "build_team_user_index",
    "collect_tournament_user_pks",
    "_CONTEXT_MMR_KEYS",
    "collect_org_mmr",
    "build_users_dict",
    "build_users_dict_with_org",
    "TournamentSerializerBase",
    "TeamSerializerForTournament",
    "TeamSerializerSlim",
    "TeamSerializer",
    "team_mmr_user_ids",
    "build_team_mmr_maps",
    "_leadership_problem_rows",
    "ManagedTeamSerializer",
    "TournamentTeamSerializer",
    "TeamLogSerializer",
    "TeamActionRequestSerializer",
    "TeamUserActionRequestSerializer",
    "TeamDeputyRequestSerializer",
    "TeamSubInRequestSerializer",
    "TeamRenameRequestSerializer",
    "users_remaining_pks",
    "_shared_draft_options",
    "_prefetched_draft_options",
    "DraftRoundForDraftSerializer",
    "DraftRoundSerializerSlim",
    "TournamentSerializerForWebSocket",
    "DraftOptionsSerializer",
    "DraftSerializerForTournament",
    "DraftSerializerSlim",
    "GameSerializerForTournament",
    "GameSerializer",
    "BracketGameSerializer",
    "BracketSaveSerializer",
    "BracketGenerateSerializer",
    "LeagueMatchSerializer",
    "TournamentsSerializer",
    "TournamentListSerializer",
    "TournamentSerializer",
    # org/league serializers that moved to org.serializers and league.serializers
    "OrganizationsSerializer",
    "LeaguesSerializer",
    "LeagueMinimalSerializer",
)

# names split out of app modules that stay behind
_TOURNAMENT_SPLIT_DEFS = {
    "app.management.prod_payload": (
        "TeamLookup",
        "TeamRef",
        "UserRef",
        "index_users",
        "parse_date_played",
        "resolve_user",
    ),
    "app.tests.test_prod_import_commands": (
        "ImportProdTournamentCommandTest",
        "SyncProdTournamentsCommandTest",
        "mmr_rows",
        "tournament_payload",
    ),
    "app.tests.test_import_order": ("TOURNAMENT_SERIALIZER_MODULES",),
    "app.tests.test_internal_endpoints": ("TournamentParticipantsEndpointTest",),
    "app.tests.test_schema_drift": (
        "GameWithoutHeroDraftSchemaDriftTest",
        "TournamentParticipantSchemaDriftTest",
        "TournamentTaskSchemaDriftTest",
    ),
}

_TOURNAMENT_RETIRED_DEFS = {
    "app.services.team_management": (
        "TeamChange",
        "TeamManagementError",
        "_apply",
        "_change_captain",
        "_dropout_mutation",
        "_ensure_tournament_user",
        "_is_dropout",
        "_is_member",
        "_is_standin",
        "_captain_source",
        "_eligibility_violations",
        "_leadership_touched_by",
        "_live_after_reopen",
        "_live_other_teams",
        "_on_other_team_error",
        "_org_settings",
        "_problem_pairs",
        "_refresh_herodrafts",
        "_standin_violations",
        "add_standin",
        "follow_captain",
        "live_conflicts",
        "mark_dropout",
        "other_team_user_ids",
        "remove_standin",
        "rename",
        "replace_captain",
        "restore_member",
        "roster_conflict_body",
        "set_captain",
        "set_deputy",
        "standin_cap",
        "sub_in",
        "broadcast_herodraft_state",
    ),
    "app.services.team_references": (
        "TeamRef",
        "TeamUsage",
        "_key",
        "_reference_relations",
        "_team_rows",
        "_usage_sort_key",
        "all_reference_keys",
        "team_references",
        "team_usage",
    ),
    "app.services.team_audit": (
        "_sorted_ids",
        "log_snapshot_fields",
        "roster_snapshot",
        "source_event",
        "write_team_log",
    ),
    "app.services.team_signals": (
        "TeamRosterChange",
        "_receiver_name",
        "change_from_log",
        "owning_team_audit",
        "send_roster_changed_on_commit",
        "team_roster_changed",
        "team_audit_owner",
    ),
    "app.services.team_leadership": (
        "successor_after_removal",
        "teams_with_leadership_problems",
    ),
    "app.services.tournament_completion": (
        "find_final_game",
        "sync_tournament_completion",
    ),
    "app.signals": (
        "_after_members_removed",
        "_before_removal",
        "_handle_empty_team",
        "_handle_reverse_member_change",
        "_write_system_log",
        "handle_team_member_removal",
        "handle_tournament_user_addition",
        "handle_tournament_user_removal",
        "sync_tournament_on_game_result",
        "track_game_winner_change",
        "team_roster_changed",
        "broadcast_roster_change",
    ),
    "app.management.commands.audit_team_leadership": ("Command",),
    "app.management.commands.import_prod_tournament": ("Command", "requests"),
    "app.management.commands.sync_prod_tournaments": ("Command", "requests"),
    "app.tests.test_team_management": (
        "AddStandinTests",
        "CaptainDraftFollowUpTests",
        "DraftBookkeepingTests",
        "DropoutTests",
        "EliminatedTeamRuleTests",
        "FixtureHelperTests",
        "HeroDraftCaptainCacheTests",
        "InvariantTests",
        "RenameTests",
        "ReplaceCaptainTests",
        "ReseatGhostDeputyTests",
        "RosterSignalTests",
        "SetCaptainTests",
        "SetDeputyTests",
        "StandinAndRestoreTests",
        "SubInTests",
        "SubInTournamentUserTests",
        "TeamManagementCacheTests",
        "TeamManagementFixture",
        "TournamentCacheTests",
        "_problems",
        "_round_team_pks",
        "_serialized_team_pk",
        "eliminate",
    ),
    "app.tests.test_team_signals": (
        "EmptyTeamAuditTests",
        "KnockedOutRosterCascadeTests",
        "SuccessionAuditTests",
        "SuccessorAfterRemovalTests",
        "SystemRowSignalTests",
        "TeamMemberRemovalTests",
        "TeamValidationTests",
        "TournamentUserRemovalCascadeTests",
        "_roster_user",
    ),
    "app.tests.test_team_roster_signal": ("TeamRosterSignalTests",),
    "app.tests.test_team_references": (
        "DraftRestartWithLinkedRoundsTests",
        "TeamReferencesFixture",
        "TeamReferencesTests",
        "TeamUsageTests",
    ),
    "app.tests.test_tournament_completion": (
        "AdvanceWinnerCompletionTest",
        "BracketShapeCompletionTest",
        "SaveBracketCompletionTest",
        "SteamLinkCompletionTest",
        "TournamentCompletionTestBase",
    ),
    "app.tournament_state": (
        "draft_round_prefetch",
        "game_prefetches",
        "qs",
        "team_prefetches",
        "tournament_prefetches",
        "tournament_state_queryset",
    ),
    "app.tournament_list": (
        "ArchiveCursor",
        "TournamentListPagination",
        "TournamentListParams",
        "_parse_cursor",
        "_parse_int",
        "_parse_open_signups",
        "_parse_organizations",
        "archive_after_q",
        "build_cursor_envelope",
        "build_page_envelope",
        "decode_archive_cursor",
        "normalize_search",
        "parse_tournament_list_params",
        "resolve_organizations",
        "tournaments_list_cache_key",
        "TOURNAMENTS_LIST_CACHE_PREFIX",
    ),
    "app.tournament_buckets": (
        "_now",
        "tournament_bucket_cutoff",
        "upcoming_q",
        "upcoming_rank",
        "utc_day_start",
    ),
    "app.functions.tournament": (
        "CreateTournamentTeamRequestSerializer",
        "create_team_from_captain",
        "serialize_tournament",
    ),
    "app.internal_client.tournaments": _TOURNAMENT_CLIENT_NAMES,
    "app.tests.test_tournament_list": (
        "LeagueMinimalSerializerTests",
        "TournamentListArchivedCursorTests",
        "TournamentListBucketTests",
        "TournamentListPaginationTests",
        "_BucketFixtureMixin",
    ),
    "app.tests.test_tournament_buckets": (
        "ArchiveCursorTests",
        "BuildPageEnvelopeTests",
        "NormalizeSearchTests",
        "ParseTournamentListParamsTests",
        "ResolveOrganizationsTests",
        "TournamentBucketCutoffTests",
        "TournamentListPaginationTests",
        "TournamentsListCacheKeyTests",
        "_b64",
    ),
    "app.tests.test_tournament_state_queries": (
        "TournamentResponseFreshTests",
        "TournamentResponseOutputTests",
        "TournamentResponseQueryCountTests",
    ),
    "app.tests.test_tournament_discovery_seed": ("TournamentDiscoverySeedTests",),
    "app.tests.test_tournament_list_cache": ("TournamentListCacheTests",),
    "app.tests.test_tournament_list_scope": ("TournamentListScopeTests",),
    "app.tests.test_build_users_dict": (
        "BuildUsersDictOrgTests",
        "BuildUsersDictNonOrgTests",
        "BuildUsersDictLeaguelessEventTests",
        "ORG_ENTRY_KEYS",
        "NONORG_ENTRY_KEYS",
    ),
    "app.tests.test_tournament_serializer": (
        "TournamentSourceEventSerializerTest",
        "TournamentLobbyConfigFieldsTest",
    ),
    "app.tests.test_team_serializer": (
        "_user",
        "TeamLeadershipApiTests",
        "TeamLeadershipMessagesTests",
        "TeamLeadershipAuditTests",
        "TeamLegacyPatchTests",
        "_discord_ids",
    ),
    "app.views.bracket": (
        "get_bracket",
        "generate_bracket",
        "save_bracket",
        "calculate_placement",
        "_downstream_started",
        "_move_downstream_team",
        "_unset_winner",
        "advance_winner",
        "set_team_placement",
        "_foreign_team_ids",
        "_bracket_game_data",
    ),
    "app.views.csv_import": (
        "_parse_int",
        "_parse_positions",
        "_update_positions_if_empty",
        "_resolve_user_for_csv_row",
        "import_csv_org",
        "_parse_mmr_cell",
        "_flush_org_mmrs",
        "_update_mmr_for_target",
        "import_csv_tournament",
        "bulk_set_org_mmrs",
    ),
    "app.tests.test_bracket": (
        "SaveBracketTest",
        "CalculatePlacementTest",
        "AdvanceWinnerPlacementTest",
        "ManualPlacementOverrideTest",
        "UnsetWinnerTest",
        "AdvanceWinnerPersistenceTest",
        "RosterGuardHelpers",
        "PlacementClearGuardTests",
        "SingleEliminationGuardBracket",
        "PlacementRequestGuardTests",
        "PlacementApplyGuardTests",
        "SingleEliminationFinalUnsetTests",
    ),
    "app.tests.test_bracket_queries": (
        "_user_ids",
        "BracketFixture",
        "build_bracket",
        "per_team_serialization",
        "BracketQueryTests",
    ),
    "app.tests.test_csv_import": (
        "OrgCSVImportTest",
        "OrgCSVImportDotaRowTest",
        "OrgCSVImportGameTypeFixtures",
        "OrgCSVImportGameTypeTest",
        "OrgCSVImportCacheTest",
    ),
    "app.tests.test_csv_import_tournament": (
        "TournamentCSVImportTest",
        "TournamentCSVImportDotaRowTest",
        "TournamentCSVImportGameTest",
    ),
    "app.tests.test_tournament_edit_config": (
        "TournamentEditConfigBase",
        "TournamentEditConfigTests",
        "TournamentLobbySteamLeagueIdTests",
        "TournamentDiscordLogsAccessTests",
    ),
    "app.tests.test_tournament_detail_cache": ("TournamentDetailStaleWriteTests",),
    "app.tests.test_tournament_league_move": ("TournamentLeagueMoveTests",),
    "app.tests.test_game_org_mmr_drafts": (
        "_make_user",
        "CaptainSuccessionRegressionTests",
        "GameOrgMmrFixtures",
        "GameOrgMmrDraftTests",
        "GameOrgMmrSuccessionTests",
        "GameOrgMmrEdgeTests",
        "DraftStyleMmrsCacheTests",
    ),
    "app.tests.test_game_org_mmr_league": (
        "_discord_seq",
        "_make_user",
        "_rating_selects",
        "_capture",
        "LeagueFixtures",
        "LeagueSnapshotTests",
        "MatchFinalizationGameMmrTests",
        "UpdateUserLeagueMmrTests",
        "OrgUserCreationSitesTests",
    ),
    "app.tests.test_game_org_mmr_payloads": (
        "_discord_ids",
        "_make_user",
        "NumericDiscordFixtures",
        "_map_queries",
        "_count",
        "OrgUsersEndpointTests",
        "OrgUserSerializerContextTests",
        "PublicPayloadGameTests",
        "TeamTotalsQueryTests",
        "UserSerializerTeamsTests",
        "ClaimRequestPayloadTests",
        "OrgUserPatchResponseTests",
        "DeadlockFreshReadTests",
    ),
    "app.tests.test_team_management_api": (
        "TeamActionRequestSerializerTests",
        "_dumps",
        "_count_queries",
        "ResponseSerializerTests",
        "TournamentLeadershipQueryTests",
        "ExceptionHandlerTests",
        "action_url",
        "ActionCase",
        "prepare_restore",
        "prepare_standins_remove",
        "prepare_sub_in",
        "prepare_replace_captain",
        "TeamApiFixture",
        "TeamActionPermissionTests",
        "LeadershipActionTests",
        "RosterActionTests",
        "CachedPermissionTests",
        "CanManageTeamTests",
        "CanManageTeamCacheTests",
        "TeamHistoryTests",
        "LegacyDeleteTests",
        "TeamUsageTests",
        "ReplaceCaptainApiTests",
        "TeamPatchPlacementGuardTests",
    ),
    "app.tests.test_team_create_permissions": ("TeamCreatePermissionTests",),
    "app.tests.test_tournament_viewer": (
        "TournamentViewerTests",
        "LeaguelessEventTournamentViewerTests",
    ),
    "app.tests.test_team_name_from_captain": ("TeamNameFromCaptainTest",),
    "app.views.admin_team": ("add_tournament_member",),
    "app.consumers": ("TournamentConsumer", "_strip_private", "public_draft_event"),
    "app.routing": ("websocket_urlpatterns",),
    "app.tests.test_add_member": (
        "AddLeagueMemberTest",
        "AddTournamentMemberTest",
        "_discord_member",
        "AddMemberGuildNicknameTest",
    ),
    "app.tests.test_team_log": ("TeamLogModelTests",),
    "app.tests.test_tournament_migration": ("TournamentFieldsTests",),
}

_TOURNAMENT_VIEW_NAMES = (
    "TournamentView",
    "TournamentsBasicView",
    "TournamentListView",
    "TournamentCreateView",
    "TEAM_MANAGE_ACTIONS",
    "TeamServiceCall",
    "TeamLogPagination",
    "_can_read_scope",
    "_scope_q",
    "_team_in_use_detail",
    "TeamView",
    "_check_can_create_team",
    "TeamCreateView",
    "GameCreateView",
    "GameView",
)

_TOURNAMENT_MODEL_NAMES = (
    "Tournament",
    "Team",
    "Game",
    "TeamLog",
    "LeadershipProblem",
    "_LEADERSHIP_MESSAGES",
    "TeamLogVia",
    "TeamLogAction",
    "DraftStyles",
    "GameMode",
    "DotaLobbyMode",
    "DotaLobbyLaunch",
    "TOURNAMNET_TYPE_CHOICES",
)

TOURNAMENT = MovedSlice(
    name="tournament",
    source_app="app",
    new_app="tournament",
    moved=frozenset(
        {
            *(
                ("app.permissions_tournament", name)
                for name in _TOURNAMENT_PERMISSION_NAMES
            ),
            *(
                (module, name)
                for module, names in _TOURNAMENT_RETIRED_DEFS.items()
                for name in names
            ),
            *(("app.internal_client", name) for name in _TOURNAMENT_CLIENT_NAMES),
            *(("app.schemas", name) for name in _TOURNAMENT_SCHEMA_NAMES),
            *(("app.serializers", name) for name in _TOURNAMENT_SERIALIZER_NAMES),
            *(("app.views_main", name) for name in _TOURNAMENT_VIEW_NAMES),
            ("app.views.internal", "get_tournament_for_task"),
            ("app.views.internal", "get_tournament_participants"),
            ("app.views.internal", "get_match_participants"),
            ("app.views.ssr", "TournamentSSRView"),
            ("app.serializers_ssr", "TournamentSerializerSSR"),
            ("app.admin", "TeamLogAdmin"),
            *(("app.models", name) for name in _TOURNAMENT_MODEL_NAMES),
            # patched on views_main before the views moved
            ("app.views_main", "build_users_dict"),
            ("app.views_main", "tournament_bucket_cutoff"),
            *(
                ("app.views", name)
                for name in (
                    *_TOURNAMENT_VIEW_NAMES,
                    *_TOURNAMENT_RETIRED_DEFS["app.views.bracket"],
                )
            ),
            *(
                (module, name)
                for module, names in _TOURNAMENT_SPLIT_DEFS.items()
                for name in names
            ),
        }
    ),
    retired_modules=frozenset(
        {"app.permissions_tournament", *_TOURNAMENT_RETIRED_DEFS}
    ),
    model_labels=frozenset({"tournament", "team", "game", "teamlog"}),
    move_migration=None,
    cached_labels=frozenset({"tournament", "team", "game"}),
)

_USER_SPLIT_DEFS = {
    "app.views_main": (
        "UserView",
        "UserCreateView",
        "current_user",
        "bulk_users",
        "steam_account_id_lookup",
        "_admin_friend_id_refusal",
        "refresh_avatar",
        "refresh_user_avatar_admin",
        "refresh_all_avatars",
    ),
    "app.functions.user": (
        "ProfileUpdateSerializer",
        "profile_update",
        "_friend_id_error",
    ),
    "app.views.user_search": ("search_users",),
    "app.views.steam_verification": (
        "_load",
        "_payload",
        "_current_id",
        "steam_verification",
    ),
    "app.serializers_ssr": ("UserSerializerSSR",),
    "app.views.ssr": ("UserSSRView",),
    "app.views.internal": ("list_users_for_avatar_check", "update_user_avatar"),
    "app.tests.test_search_users": ("SearchUsersTest",),
    "app.tests.test_user_delete_route": ("UserDeleteRouteTests",),
    "app.tests.test_current_user_membership": ("MemberOrganizationIdsTests",),
    "app.tests.test_user_partial_patch": ("PartialUserPatchTests",),
    "app.tests.test_user_mmr_verification": ("CustomUserMMRVerificationTest",),
    "app.tests.test_user_privilege_fields": ("UserPrivilegeFieldsTests",),
    "app.tests.test_steam_account_id_conflict": (
        "SteamAccountIdConflictTests",
        "SteamAccountIdLookupTests",
        "SteamAccountIdConflictLabelTests",
        "_org_user_url",
        "_reload",
        "OrgUserPatchVerificationTests",
        "UserPatchVerificationTests",
        "AdminLookupBudgetTest",
    ),
    "app.tests.test_views_main_auth": ("RefreshAllAvatarsRateLimitTest",),
    "app.tests.test_internal_avatar_and_sweep": (
        "ListDiscordLinkedUsersTest",
        "ListDiscordGuildIdsTest",
        "BulkUpdateUserAvatarsTest",
    ),
    "app.tests.test_ssr_views": ("SSREndpointTests",),
}

USER = MovedSlice(
    name="user",
    source_app="app",
    new_app="user",
    moved=frozenset(
        {
            *(
                (module, name)
                for module, names in _USER_SPLIT_DEFS.items()
                for name in names
            ),
            ("app.serializers", "UserPkField"),
            ("app.serializers", "PositionsSerializer"),
            ("app.serializers", "TournamentUserSerializer"),
            ("app.serializers", "UserSerializer"),
            ("app.schemas", "TournamentUserSchema"),
            ("app.user_cache", "serialize_user_core"),
            ("app.user_cache", "serialize_users_core"),
            ("app.tests.test_user_core_cache", "SerializeUserCoreTests"),
            ("app.tests.test_user_core_cache", "BulkUsersCacheTests"),
            (
                "app.tests.test_tournament_user_schema",
                "TournamentUserSchemaDisplayNameTest",
            ),
            (
                "app.tests.test_user_serializer_discord_names",
                "UserSerializerDiscordNamesTest",
            ),
            (
                "app.tests.test_user_serializer_discord_names",
                "NoSerializerEmitsCustomUserGuildNicknameTest",
            ),
            ("app.tests.test_user_serializer_discord_names", "_serializer_sources"),
            ("app.tests.test_user_serializer_discord_names", "_in_customuser_meta"),
            ("app.tests.test_user_serializer_payload", "UserSerializerPayloadTest"),
            ("app.tests.test_schema_reexports", "AppSchemaReexportTests"),
            ("app.tasks.avatar_refresh", "_is_test_environment"),
            ("app.tasks.avatar_refresh", "_is_avatar_url_valid"),
            ("app.tasks.avatar_refresh", "_fetch_discord_avatar"),
            ("app.tasks.avatar_refresh", "_check_and_update_user"),
            ("app.tasks.avatar_refresh", "refresh_discord_avatars"),
            ("app.tasks.avatar_refresh", "refresh_single_user_avatar"),
            ("app.tasks.avatar_refresh", "refresh_avatars_batched"),
            ("app.tasks.avatar_refresh", "refresh_all_discord_data"),
            ("app.tasks.discord_name_sync", "_sync_targets"),
            ("app.tasks.discord_name_sync", "sync_active_org_discord_names"),
            ("app.tasks.discord_name_sync", "sync_org_discord_names"),
            ("app.internal_client.users", "get_users_for_avatar_check"),
            ("app.internal_client.users", "update_user_avatar"),
            ("app.internal_client.users", "list_discord_linked_users"),
            ("app.internal_client.users", "list_discord_guild_ids"),
            ("app.internal_client.users", "bulk_update_user_avatars"),
            ("app.internal_client.users", "list_discord_name_sync_targets"),
            ("app.internal_client.users", "bulk_update_member_names"),
            ("app.utils.avatar_utils", "refresh_user_avatar"),
            ("app.management.prod_payload", "steam_account_id"),
            ("app.management.prod_payload", "position_values"),
            ("app.management.prod_payload", "create_positions"),
            ("app.management.commands.refresh_avatars", "Command"),
            ("app.management.commands.sync_prod_users", "Command"),
            ("app.tests.test_avatar_refresh_batched", "_user_row"),
            ("app.tests.test_avatar_refresh_batched", "AvatarRefreshBatchedTest"),
            ("app.tests.test_discord_name_sync_task", "_member"),
            ("app.tests.test_discord_name_sync_task", "DiscordNameSyncTaskTests"),
            ("app.tests.test_discord_name_sync_beat", "DiscordNameSyncBeatTests"),
            ("app.tests.test_prod_import_commands", "fake_response"),
            ("app.tests.test_prod_import_commands", "prod_user"),
            ("app.tests.test_prod_import_commands", "SyncProdUsersCommandTest"),
            ("app.internal_client", "bulk_update_member_names"),
            ("app.internal_client", "bulk_update_user_avatars"),
            ("app.internal_client", "get_users_for_avatar_check"),
            ("app.internal_client", "list_discord_guild_ids"),
            ("app.internal_client", "list_discord_linked_users"),
            ("app.internal_client", "list_discord_name_sync_targets"),
            ("app.internal_client", "update_user_avatar"),
            ("app.display_names", "first_name"),
            ("app.display_names", "user_display_name"),
            ("app.steam_accounts", "steam_account_id_holder"),
            ("app.steam_accounts", "steam_account_id_identity"),
            ("app.steam_accounts", "steam_account_id_conflict_payload"),
            ("app.steam_accounts", "_require_id"),
            ("app.steam_accounts", "_apply_verification"),
            ("app.steam_accounts", "log_steam_verification_change"),
            ("app.steam_accounts", "mark_steam_account_verified"),
            ("app.steam_accounts", "clear_steam_account_verification"),
            ("app.steam_accounts", "steam_verification_payload"),
            ("app.discord_accounts", "_GameProfileSnapshot"),
            ("app.discord_accounts", "_positions_set"),
            ("app.discord_accounts", "_snapshot_game_profiles"),
            ("app.discord_accounts", "_carry_over_game_profiles"),
            ("app.discord_accounts", "merge_discord_accounts"),
            ("app.discord_accounts", "find_split_discord_accounts"),
            ("app.pipelines", "save_discord"),
            ("app.pipelines", "associate_by_discord_id"),
            ("app.pipelines", "associate_by_discord_username"),
            ("app.management.commands.reclaim_discord_accounts", "Command"),
            ("app.models", "PositionsModel"),
            ("app.models", "ProfileClaimRequest"),
            ("app.tests.test_discord_pipeline_names", "_social"),
            ("app.tests.test_discord_pipeline_names", "SaveDiscordGlobalNameTest"),
            ("app.tests.test_discord_reclaim", "_social"),
            ("app.tests.test_discord_reclaim", "AssociateByDiscordIdTest"),
            ("app.tests.test_discord_reclaim", "MergeDiscordAccountsTest"),
            ("app.tests.test_discord_reclaim", "_discarded"),
            ("app.tests.test_discord_reclaim", "MergeDiscardedRowsTest"),
            ("app.tests.test_discord_reclaim", "MergeOrgMemberDependentsTest"),
            ("app.tests.test_discord_reclaim", "MergeProfileCarryoverCoverageTest"),
            ("app.tests.test_discord_reclaim", "MergeWithoutBaseProfileTest"),
            ("app.tests.test_discord_reclaim", "GetOrgUserPhantomGuardTest"),
            ("app.tests.test_discord_reclaim", "SaveDiscordCollisionTest"),
            ("app.tests.test_display_names", "FirstNameTest"),
            ("app.tests.test_display_names", "UserDisplayNameTest"),
            ("org.permissions", "is_site_admin"),
            ("app.permissions_org", "is_site_admin"),
        }
    ),
    retired_modules=frozenset(
        {
            "app.functions.user",
            "app.views.user_search",
            "app.views.steam_verification",
            "app.functions",
            "app.tests.test_search_users",
            "app.tests.test_user_delete_route",
            "app.tests.test_current_user_membership",
            "app.tests.test_user_partial_patch",
            "app.tests.test_user_mmr_verification",
            "app.tests.test_user_privilege_fields",
            "app.tests.test_steam_account_id_conflict",
            "app.schemas",
            "app.user_cache",
            "app.tests.test_user_core_cache",
            "app.tests.test_tournament_user_schema",
            "app.tests.test_user_serializer_discord_names",
            "app.tests.test_user_serializer_payload",
            "app.tests.test_schema_reexports",
            "app.tasks",
            "app.tasks.avatar_refresh",
            "app.tasks.discord_name_sync",
            "app.internal_client.users",
            "app.utils.avatar_utils",
            "app.management.prod_payload",
            "app.management.commands.refresh_avatars",
            "app.management.commands.sync_prod_users",
            "app.tests.test_avatar_refresh_batched",
            "app.tests.test_discord_name_sync_task",
            "app.tests.test_discord_name_sync_beat",
            "app.tests.test_prod_import_commands",
            "app.utils",
            "app.steam_accounts",
            "app.pipelines",
            "app.tests.test_discord_pipeline_names",
            "app.tests.test_discord_reclaim",
            "app.tests.test_display_names",
            "app.display_names",
            "app.discord_accounts",
            "app.management.commands.reclaim_discord_accounts",
        }
    ),
    model_labels=frozenset({"positionsmodel", "profileclaimrequest"}),
    move_migration=None,
    cached_labels=frozenset(),
)

RAW_REDIS = MovedSlice(
    name="raw-redis",
    source_app="app",
    new_app="common",
    moved=frozenset(
        {
            ("app.redis_client", "get_redis_client"),
            ("app.redis_client", "set_client_for_tests"),
            ("app.redis_keys", "namespaced_key"),
            ("app.tests.test_redis_client", "RedisClientTimeoutTests"),
            ("app.tests.test_redis_client", "RedisClientRegistryTests"),
        }
    ),
    retired_modules=frozenset(
        {"app.redis_client", "app.redis_keys", "app.tests.test_redis_client"}
    ),
    model_labels=frozenset(),
    move_migration=None,
    cached_labels=frozenset(),
    back_edge_modules=frozenset({"common.redis_client", "common.redis_keys"}),
)

WEBSOCKET_INFRA = MovedSlice(
    name="websocket-infra",
    source_app="app",
    new_app="common",
    moved=frozenset(
        {
            ("app.consumer_db", "consumer_db"),
            ("app.channel_layers", "CancelSafeChannelLock"),
            ("app.channel_layers", "PerLoopChannelLock"),
            ("app.channel_layers", "LoopSafeRedisChannelLayer"),
            ("app.tests.test_consumer_db_isolation", "Gate"),
            ("app.tests.test_consumer_db_isolation", "_team_draft"),
            ("app.tests.test_consumer_db_isolation", "_hero_draft"),
            ("app.tests.test_consumer_db_isolation", "ConsumerDbIsolationTests"),
            ("app.tests.test_consumer_db_isolation", "ConsumerDbContentionTests"),
            ("app.tests.test_consumer_db_isolation", "ConsumerDbExecutorTests"),
            (
                "app.tests.test_consumer_db_isolation",
                "ConsumerDbConnectionCleanupTests",
            ),
            ("app.tests.test_consumer_db_isolation", "DraftOrderLoopTests"),
            ("app.tests.test_consumer_db_isolation", "ChannelLayerCleanLockLoopTests"),
        }
    ),
    retired_modules=frozenset(
        {
            "app.channel_layers",
            "app.consumer_db",
            "app.tests.test_consumer_db_isolation",
        }
    ),
    model_labels=frozenset(),
    move_migration=None,
    cached_labels=frozenset(),
    back_edge_modules=frozenset({"common.channel_layers", "common.consumer_db"}),
)

INTERNAL_TRANSPORT = MovedSlice(
    name="internal-transport",
    source_app="app",
    new_app="common",
    moved=frozenset(
        {
            ("app.internal_client.transport", n)
            for n in (
                "InternalAPIUnavailable",
                "headers",
                "log_http_error",
                "log_network_error",
                "post",
                "patch",
                "get",
                "delete",
                "api_get",
            )
        }
        | {
            ("app.tests.test_internal_client_delete", "InternalDeleteTests"),
            ("app.tests.test_internal_client", "InternalClientHeadersTest"),
            ("app.tests.test_internal_client", "InternalClientPostTest"),
            ("app.tests.test_internal_client", "InternalClientPatchTest"),
            ("app.tests.test_internal_client", "InternalClientGetTest"),
            ("app.internal_client", "InternalAPIUnavailable"),
            ("app.internal_client", "transport"),
        }
    ),
    retired_modules=frozenset(
        {
            "app.internal_client.transport",
            "app.tests.test_internal_client_delete",
        }
    ),
    model_labels=frozenset(),
    move_migration=None,
    cached_labels=frozenset(),
    back_edge_modules=frozenset({"common.internal_client.transport"}),
)

INTERNAL_API_AUTH = MovedSlice(
    name="internal-api-auth",
    source_app="app",
    new_app="common",
    moved=frozenset(
        {
            ("app.auth", n)
            for n in (
                "_ip_in_allowlist",
                "_get_client_ip",
                "InternalServiceUser",
                "InternalServiceAuth",
                "IsInternalService",
            )
        }
        | {("app.internal_validation", "validate_required")}
        | {
            ("app.tests.test_internal_auth", n)
            for n in (
                "InternalServiceAuthTest",
                "IsInternalServiceTest",
                "_auth_request",
                "InternalServiceAuthForwardedForTest",
                "InternalServiceAuthBehindCdnTest",
                "InternalServiceAllowlistEntryTest",
                "TrustingCdnRangesTest",
            )
        }
        | {("app.tests.test_internal_client", "InternalClientAuthRoundTripTest")}
    ),
    retired_modules=frozenset(
        {
            "app.auth",
            "app.internal_validation",
            "app.tests.test_internal_auth",
            "app.tests.test_internal_client",
        }
    ),
    model_labels=frozenset(),
    move_migration=None,
    cached_labels=frozenset(),
    back_edge_modules=frozenset({"common.internal_api"}),
)

CACHE_UTILS = MovedSlice(
    name="cache-utils",
    source_app="app",
    new_app="common",
    moved=frozenset(
        {
            ("app.cache_utils", n)
            for n in ("invalidate_obj", "invalidate_model", "invalidate_after_commit")
        }
    ),
    retired_modules=frozenset({"app.cache_utils"}),
    model_labels=frozenset(),
    move_migration=None,
    cached_labels=frozenset(),
    back_edge_modules=frozenset(),
)

STEAM_VERIFICATION = MovedSlice(
    name="steam-verification",
    source_app="app",
    new_app="user",
    moved=frozenset(
        {
            ("app.permissions_steam", "VerifyGrant"),
            ("app.permissions_steam", "_self_signups"),
            ("app.permissions_steam", "self_signup_events"),
            ("app.permissions_steam", "_is_site_staff"),
            ("app.permissions_steam", "can_verify_steam_account"),
            ("app.permissions_steam", "can_view_steam_verification"),
            ("app.steam_verification_schemas", "SteamVerificationOut"),
            ("app.steam_verification_schemas", "SteamVerificationIn"),
            ("app.steam_verification_schemas", "SteamVerificationApi"),
            ("app.export_steam_verification_schema", "bundle"),
            (
                "app.tests.test_steam_verification_permissions",
                "SteamVerifyPermissionTests",
            ),
            ("app.tests.test_steam_verification_endpoint", "_url"),
            (
                "app.tests.test_steam_verification_endpoint",
                "SteamVerificationEndpointTests",
            ),
            (
                "app.tests.test_steam_verification_endpoint",
                "SteamVerificationCacheTests",
            ),
            ("app.tests.test_steam_verification_endpoint", "_clean_env"),
            ("app.tests.test_steam_verification_endpoint", "ExporterTest"),
        }
    ),
    retired_modules=frozenset(
        {
            "app.permissions_steam",
            "app.steam_verification_schemas",
            "app.export_steam_verification_schema",
            "app.tests.test_steam_verification_permissions",
            "app.tests.test_steam_verification_endpoint",
        }
    ),
    model_labels=frozenset(),
    move_migration=None,
    cached_labels=frozenset(),
)

MOVED_SLICES: tuple[MovedSlice, ...] = (
    HERO_DRAFT,
    TEAM_DRAFT,
    ORG,
    LEAGUE,
    TOURNAMENT,
    USER,
    RAW_REDIS,
    WEBSOCKET_INFRA,
    STEAM_VERIFICATION,
    INTERNAL_TRANSPORT,
    INTERNAL_API_AUTH,
    CACHE_UTILS,
)

# Installed for the web only: nothing worker-reachable imports them.
WEB_ONLY_APPS: frozenset[str] = frozenset()

# Plain packages: no models, no migrations, never registered as an app.
PACKAGE_ONLY_TARGETS: frozenset[str] = frozenset({"common"})

# `moved` omits retired-module definitions for these renamed or split modules.
RETIRED_DEFS_GRANDFATHERED: frozenset[str] = frozenset(
    {HERO_DRAFT.name, TEAM_DRAFT.name, ORG.name}
)

# retired module -> where its defs live now, when that is not the same path
# under the new app; None: no single home file to check (renamed within the
# source app, or a retired package).
RETIRED_MODULE_HOMES: dict[str, str | None] = {
    "app.channel_layers": "common.channel_layers",
    "app.consumer_db": "common.consumer_db",
    "app.tests.test_consumer_db_isolation": "common.tests.test_consumer_db_isolation",
    "app.functions.user": "user.views_profile",
    "app.views.user_search": "user.views_search",
    "app.views.steam_verification": "user.views_steam_verification",
    "app.functions": None,
    "app.tests.test_search_users": "user.tests.test_search_users",
    "app.tests.test_user_delete_route": "user.tests.test_user_delete_route",
    "app.tests.test_current_user_membership": "user.tests.test_current_user_membership",
    "app.tests.test_user_partial_patch": "user.tests.test_user_partial_patch",
    "app.tests.test_user_mmr_verification": "user.tests.test_user_mmr_verification",
    "app.tests.test_user_privilege_fields": "user.tests.test_user_privilege_fields",
    "app.tests.test_steam_account_id_conflict": "user.tests.test_steam_account_id_conflict",
    "app.schemas": "user.schemas",
    "app.user_cache": "user.cache",
    "app.tests.test_user_core_cache": "user.tests.test_user_core_cache",
    "app.tests.test_tournament_user_schema": "user.tests.test_tournament_user_schema",
    "app.tests.test_user_serializer_discord_names": "user.tests.test_user_serializer_discord_names",
    "app.tests.test_user_serializer_payload": "user.tests.test_user_serializer_payload",
    "app.tests.test_schema_reexports": "user.tests.test_schema_reexports",
    "app.tasks": None,
    "app.tasks.avatar_refresh": "user.tasks.avatar_refresh",
    "app.tasks.discord_name_sync": "user.tasks.discord_name_sync",
    "app.internal_client.users": "user.internal_client",
    "app.utils.avatar_utils": "user.avatar",
    "app.management.prod_payload": "user.management.prod_payload",
    "app.management.commands.refresh_avatars": "user.management.commands.refresh_avatars",
    "app.management.commands.sync_prod_users": "user.management.commands.sync_prod_users",
    "app.tests.test_avatar_refresh_batched": "user.tests.test_avatar_refresh_batched",
    "app.tests.test_discord_name_sync_task": "user.tests.test_discord_name_sync_task",
    "app.tests.test_discord_name_sync_beat": "user.tests.test_discord_name_sync_beat",
    "app.tests.test_prod_import_commands": "user.tests.test_prod_import_commands",
    "app.permissions_steam": "user.steam_verification.permissions",
    "app.steam_verification_schemas": "user.steam_verification.schemas",
    "app.export_steam_verification_schema": "user.steam_verification.export_schema",
    "app.tests.test_steam_verification_permissions": "user.tests.test_steam_verification_permissions",
    "app.tests.test_steam_verification_endpoint": "user.tests.test_steam_verification_endpoint",
    "app.utils": None,
    "app.tests.test_league_rating": None,
    "app.permissions_tournament": "tournament.permissions",
    "app.tournament_state": "tournament.state",
    "app.tournament_list": "tournament.listing",
    "app.tournament_buckets": "tournament.buckets",
    "app.functions.tournament": "tournament.functions",
    "app.internal_client.tournaments": "tournament.internal_client",
    "app.views.admin_team": "tournament.views.members",
    "app.tests.test_tournament_migration": "tournament.tests.test_tournament_fields",
    "app.auth": "common.internal_api.auth",
    "app.internal_validation": "common.internal_api.validation",
    "app.tests.test_internal_auth": "common.tests.test_internal_api_auth",
    "app.tests.test_internal_client": "common.tests.test_internal_api_roundtrip",
}

# target app -> production file (relative to backend/) -> what it may import from that app
ALLOWED_BACK_EDGES: dict[str, dict[str, BackEdge]] = {
    "draft": {
        "app/exception_handler.py": BackEdge(
            frozenset({"ConfigurationError"}),
            "global DRF handler maps hero-draft configuration failures",
        ),
    },
    "org": {
        "app/views_main.py": BackEdge(
            frozenset({"Organization"}), "home_stats cross-domain aggregate"
        ),
        "app/admin.py": BackEdge(
            frozenset(
                {
                    "api",
                    "release_earning_sends",
                    "handle_credential_owner_loss",
                    "lock_account_memberships",
                    "clear_mmr_verifier",
                }
            ),
            "CustomUser admin delete checks standing blockers, releases promo "
            "earning sends, revokes connection authority, revisions MMR verifier "
            "removal and records standing on user deletion",
        ),
        "app/serializers_ssr.py": BackEdge(
            frozenset({"org_theme_ssr_fields"}),
            "event SSR payload carries its organization's theme",
        ),
    },
    "league": {
        "app/views_main.py": BackEdge(
            frozenset({"League"}),
            "home_stats caches on and counts League as a cross-domain home-page "
            "aggregate",
        ),
    },
    "user": {
        "app/models.py": BackEdge(
            frozenset(
                {
                    "BaseUserProfile",
                    "DotaUserProfile",
                    "PositionsModel",
                    "track_user_identity",
                }
            ),
            "CustomUser profile accessors and MODEL_APPS-safe identity mutation hook",
        ),
    },
    "tournament": {
        "app/models.py": BackEdge(
            frozenset({"TeamStateDeletionModel", "TeamStateDeletionQuerySet"}),
            "CustomUser deletes record surviving team states through the owned "
            "collector; the module imports only Django at load time",
        ),
        "app/exception_handler.py": BackEdge(
            frozenset({"PlacementRosterConflict", "TeamManagementError"}),
            "global DRF handler maps TeamManagementError and PlacementRosterConflict",
        ),
        "app/views_main.py": BackEdge(
            frozenset({"Game", "Tournament"}),
            "home_stats cross-domain aggregate",
        ),
    },
}

# (file relative to backend/, name) -> why a source-app module may define a moved name
ALLOWED_NAME_COLLISIONS: dict[tuple[str, str], str] = {
    ("app/tests/test_redis_namespace.py", "_reload"): (
        "Reloads backend.settings; unrelated to the moved user re-fetch helper."
    ),
    ("app/tests/test_settings_env_overrides.py", "_reload"): (
        "Reloads backend.settings; unrelated to the moved user re-fetch helper."
    ),
}

GUARD_FILE = "tests/test_app_boundaries.py"


def _package_exists(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def find_registration_violations(
    slices: tuple[MovedSlice, ...],
    model_apps: frozenset[str],
    installed_apps: frozenset[str],
    package_exists: Callable[[str], bool],
) -> list[str]:
    violations: list[str] = []
    for s in slices:
        if s.new_app not in PACKAGE_ONLY_TARGETS and s.back_edge_modules is not None:
            violations.append(
                f"[{s.name}] back_edge_modules set on a non-package-only target"
            )
        if s.new_app in PACKAGE_ONLY_TARGETS:
            if s.model_labels or s.cached_labels or s.move_migration is not None:
                violations.append(f"[{s.name}] package-only target has model state")
            if s.new_app in model_apps or s.new_app in installed_apps:
                violations.append(f"[{s.name}] package-only target is registered")
            if not package_exists(s.new_app):
                violations.append(f"[{s.name}] package-only target is not importable")
        elif s.new_app in WEB_ONLY_APPS:
            if s.new_app not in installed_apps:
                violations.append(f"[{s.name}] web-only target is not installed")
            if s.new_app in model_apps:
                violations.append(f"[{s.name}] web-only target is in MODEL_APPS")
        elif s.new_app not in model_apps:
            violations.append(f"[{s.name}] target is missing from MODEL_APPS")
    return violations


def _module_of(path: str) -> str:
    parts = Path(path).with_suffix("").parts
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _package_of(path: str) -> str:
    module = _module_of(path)
    if Path(path).name == "__init__.py":
        return module
    return module.rpartition(".")[0]


def _resolve(node: ast.ImportFrom, path: str) -> str:
    if node.level == 0:
        return node.module or ""
    package = _package_of(path).split(".")
    base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
    return ".".join([*base, node.module] if node.module else base)


def _within(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(f"{prefix}.")


def _is_label_reference(value: str, app_label: str, model_label: str) -> bool:
    label = f"{app_label}.{model_label}"
    folded = value.casefold()
    return folded == label or folded.startswith((f"{label}.", f"{label}_"))


def _is_command_module(module_name: str) -> bool:
    return ".management.commands." in f".{module_name}"


def _is_test_module(path: str) -> bool:
    p = Path(path)
    return "tests" in p.parts or p.name.startswith("test_")


def _top_level_names(tree: ast.Module) -> Iterator[tuple[str, int]]:
    for node in tree.body:
        if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            yield node.name, node.lineno
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    yield target.id, node.lineno
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            yield node.target.id, node.lineno


def _top_level_defs(tree: ast.Module) -> Iterator[tuple[str, int]]:
    for node in tree.body:
        if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            yield node.name, node.lineno


def _is_migration_code(path: str) -> bool:
    p = Path(path)
    return "migrations" in p.parts or (_is_test_module(path) and "migration" in p.stem)


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _imported(
    tree: ast.Module, path: str
) -> Iterator[tuple[str, str | None, int, bool]]:
    """Yield (module, imported name or None for plain import, line, type_checking)."""
    type_checking: set[int] = {
        id(inner)
        for node in ast.walk(tree)
        if isinstance(node, ast.If) and _is_type_checking(node.test)
        for stmt in node.body
        for inner in ast.walk(stmt)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, None, node.lineno, id(node) in type_checking
        elif isinstance(node, ast.ImportFrom):
            module = _resolve(node, path)
            for alias in node.names:
                yield module, alias.name, node.lineno, id(node) in type_checking


def _is_back_edge(s: MovedSlice, module: str, name: str | None) -> bool:
    if s.back_edge_modules is None:
        return _within(module, s.new_app)
    full = f"{module}.{name}" if name else module
    return any(
        _within(module, scope) or _within(full, scope) for scope in s.back_edge_modules
    )


def _back_edge_imports(
    tree: ast.Module, path: str, slices: tuple[MovedSlice, ...]
) -> dict[str, dict[str, bool]]:
    """new_app -> imported name -> whether every import of it is TYPE_CHECKING-only."""
    edges: dict[str, dict[str, bool]] = {}
    if _is_test_module(path):
        return edges
    for s in slices:
        if not _within(_module_of(path), s.source_app):
            continue
        for module, name, _line, type_checking in _imported(tree, path):
            if _is_back_edge(s, module, name):
                names = edges.setdefault(s.new_app, {})
                key = name or module
                names[key] = names.get(key, True) and type_checking
    return edges


def collect_back_edges(
    source: str, path: str, slices: tuple[MovedSlice, ...] = MOVED_SLICES
) -> dict[str, set[str]]:
    if _is_test_module(path):
        return {}
    tree = ast.parse(source, filename=path)
    return {
        new_app: set(names)
        for new_app, names in _back_edge_imports(tree, path, slices).items()
    }


def find_violations(
    source: str,
    path: str,
    slices: tuple[MovedSlice, ...] = MOVED_SLICES,
    back_edges: dict[str, dict[str, BackEdge]] = ALLOWED_BACK_EDGES,
    collisions: dict[tuple[str, str], str] = ALLOWED_NAME_COLLISIONS,
) -> list[str]:
    tree = ast.parse(source, filename=path)
    module_name = _module_of(path)
    found: list[str] = []
    for s in slices:
        re_exports = {
            (_module_of(file), name)
            for file, edge in back_edges.get(s.new_app, {}).items()
            if file != path
            for name in edge.names
        }
        forbidden = s.moved | re_exports
        moved_here = {name for old, name in s.moved if old == module_name}
        for name, line in _top_level_names(tree):
            if name in moved_here:
                found.append(
                    f"{path}:{line}: [{s.name}] {name} redefined in {module_name}"
                )
        if _within(module_name, s.source_app):
            moved_names = {name for _old, name in s.moved} - moved_here
            command_module = _is_command_module(module_name)
            for name, line in _top_level_defs(tree):
                if name == "Command" and command_module:
                    continue
                if name in moved_names and (path, name) not in collisions:
                    found.append(
                        f"{path}:{line}: [{s.name}] moved name {name} redefined "
                        f"in {module_name}; not in ALLOWED_NAME_COLLISIONS"
                    )

        for module, name, line, _type_checking in _imported(tree, path):
            full = f"{module}.{name}" if name else module
            if name and (module, name) in forbidden:
                found.append(f"{path}:{line}: [{s.name}] imports {name} via {module}")
            if any(_within(module, r) or _within(full, r) for r in s.retired_modules):
                found.append(f"{path}:{line}: [{s.name}] imports retired module {full}")

        if not _is_migration_code(path):
            for line, what in _references_moved_model(tree, s):
                found.append(f"{path}:{line}: [{s.name}] {what}")
        prefixes = [f"{old}.{name}" for old, name in s.moved] + sorted(
            s.retired_modules
        )
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            value = node.value
            is_label = any(
                _is_label_reference(value, s.source_app, label)
                for label in s.model_labels
            )
            if not is_label and any(_within(value, p) for p in prefixes):
                found.append(
                    f"{path}:{node.lineno}: [{s.name}] string back-door {value!r}"
                )
        if s.back_edge_modules == frozenset() and not _within(module_name, s.new_app):
            found.extend(_reexports_through_source(tree, path, s))

    for new_app, names in _back_edge_imports(tree, path, slices).items():
        allowed = back_edges.get(new_app, {}).get(path)
        if allowed is None:
            found.append(
                f"{path}: imports {sorted(names)} from {new_app}; not in ALLOWED_BACK_EDGES"
            )
            continue
        for name in sorted(names.keys() - allowed.names):
            found.append(
                f"{path}: imports {name} from {new_app}; not listed in ALLOWED_BACK_EDGES"
            )
        for name in sorted(allowed.type_only & names.keys()):
            if not names[name]:
                found.append(
                    f"{path}: imports {name} from {new_app} at runtime; "
                    "ALLOWED_BACK_EDGES allows it only under TYPE_CHECKING"
                )
    return found


def _reexports_through_source(
    tree: ast.Module, path: str, s: MovedSlice
) -> Iterator[str]:
    moved_names = {name for _old, name in s.moved}
    for module, name, line, _type_checking in _imported(tree, path):
        if name in moved_names and _within(module, s.source_app):
            yield f"{path}:{line}: [{s.name}] re-exports {name} via {module}"
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        module, _dot, name = node.value.rpartition(".")
        if module and name in moved_names and _within(module, s.source_app):
            yield f"{path}:{node.lineno}: [{s.name}] re-exports {name} via {module}"


def find_stale_back_edges(
    observed: dict[str, dict[str, set[str]]],
    back_edges: dict[str, dict[str, BackEdge]] = ALLOWED_BACK_EDGES,
) -> list[str]:
    stale: list[str] = []
    for new_app, files in back_edges.items():
        for path, edge in files.items():
            unused = edge.names - observed.get(new_app, {}).get(path, set())
            stale.extend(
                f"{path}: ALLOWED_BACK_EDGES[{new_app!r}] lists {name}, no longer imported"
                for name in sorted(unused)
            )
    return stale


def _migration_key(path: str) -> tuple[str, str]:
    p = Path(path)
    return p.parent.parent.name, p.stem


def _references_moved_model(
    tree: ast.Module, s: MovedSlice
) -> Iterator[tuple[int, str]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if any(
                _is_label_reference(node.value, s.source_app, label)
                for label in s.model_labels
            ):
                yield node.lineno, f"lazy model label {node.value!r}"
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else None
            if isinstance(func, ast.Name):
                name = func.id
            if name != "get_model" or len(node.args) < 2:
                continue
            app_arg, model_arg = node.args[0], node.args[1]
            if (
                isinstance(app_arg, ast.Constant)
                and app_arg.value == s.source_app
                and isinstance(model_arg, ast.Constant)
                and isinstance(model_arg.value, str)
                and model_arg.value.casefold() in s.model_labels
            ):
                yield (
                    node.lineno,
                    f"get_model({app_arg.value!r}, {model_arg.value!r})",
                )


def find_migration_ancestry_violations(
    slices: tuple[MovedSlice, ...],
    migration_files: Iterable[tuple[str, str]],
    ancestors: Callable[[tuple[str, str]], set[tuple[str, str]]],
) -> list[str]:
    """migration_files: (path like "<app>/migrations/<name>.py", source)."""
    files = list(migration_files)
    found: list[str] = []
    for s in slices:
        before_move: set[tuple[str, str]] | None = None
        for path, source in files:
            key = _migration_key(path)
            if key[0] == s.source_app:
                continue
            tree = ast.parse(source, path)
            lines = sorted({line for line, _ in _references_moved_model(tree, s)})
            if not lines:
                continue
            if s.move_migration is None:
                found.append(
                    f"{path}:{lines[0]}: [{s.name}] uses {s.source_app} models that "
                    f"moved to {s.new_app} before the 0.24.0 squash"
                )
                continue
            if before_move is None:
                before_move = ancestors(s.move_migration)
            if key not in before_move:
                found.append(
                    f"{path}:{lines[0]}: [{s.name}] uses {s.source_app} models moved by "
                    f"{'.'.join(s.move_migration)} but is not its ancestor"
                )
    return found


def _python_files(base: Path) -> Iterator[tuple[Path, str]]:
    for file in sorted(base.rglob("*.py")):
        rel = file.relative_to(base).as_posix()
        if "migrations" in Path(rel).parts or rel == GUARD_FILE:
            continue
        yield file, rel


def _migration_files(base: Path) -> Iterator[tuple[str, str]]:
    for file in sorted(base.rglob("*.py")):
        if file.parent.name == "migrations" and file.name != "__init__.py":
            yield file.relative_to(base).as_posix(), file.read_text()


def find_unlisted_retired_defs(
    slices: tuple[MovedSlice, ...],
    base: Path,
    homes: dict[str, str | None] = RETIRED_MODULE_HOMES,
    grandfathered: frozenset[str] = RETIRED_DEFS_GRANDFATHERED,
) -> list[str]:
    """Retired modules whose new home defines a top-level name not in `moved`."""
    found: list[str] = []
    for s in slices:
        if s.name in grandfathered:
            continue
        for module in sorted(s.retired_modules):
            if module in homes:
                home = homes[module]
            else:
                home = s.new_app + module.removeprefix(s.source_app)
            if home is None:
                continue
            path = base / Path(*home.split(".")).with_suffix(".py")
            if not path.exists():
                found.append(
                    f"[{s.name}] {module}: new home {home} not found; "
                    "map it in RETIRED_MODULE_HOMES"
                )
                continue
            listed = {name for old, name in s.moved if old == module}
            tree = ast.parse(path.read_text(), filename=str(path))
            for name, _line in _top_level_defs(tree):
                if name not in listed:
                    found.append(f"[{s.name}] {module}.{name} missing from moved")
    return found


FIXTURE_SLICE = MovedSlice(
    name="fixture",
    source_app="src",
    new_app="dst",
    moved=frozenset({("src.models", "Moved"), ("src.views", "MovedView")}),
    retired_modules=frozenset({"src.old"}),
    model_labels=frozenset({"moved"}),
    move_migration=("src", "0002_move"),
    cached_labels=frozenset({"moved"}),
)

FIXTURE_EDGES: dict[str, dict[str, BackEdge]] = {
    "dst": {
        "src/state.py": BackEdge(frozenset({"Moved"}), "fixture"),
        "src/models.py": BackEdge(
            frozenset({"Moved"}), "fixture", type_only=frozenset({"Moved"})
        ),
    },
}

FIXTURE_COLLISIONS: dict[tuple[str, str], str] = {
    ("src/client.py", "MovedView"): "fixture",
}

FIXTURE_MIGRATION = ("other", "0003_x")
FIXTURE_MIGRATION_PATH = "other/migrations/0003_x.py"


_FIXTURE_HELPER_MODULES = frozenset({"common.redis_client", "common.redis_keys"})

FIXTURE_UTILITY_SLICE = MovedSlice(
    name="fixture-utility",
    source_app="src",
    new_app="common",
    moved=frozenset(
        {
            ("src.redis_client", "get_redis_client"),
            ("src.redis_keys", "namespaced_key"),
        }
    ),
    retired_modules=frozenset({"src.redis_client", "src.redis_keys"}),
    model_labels=frozenset(),
    move_migration=None,
    cached_labels=frozenset(),
    back_edge_modules=_FIXTURE_HELPER_MODULES,
)

FIXTURE_UTILITY_EDGES: dict[str, dict[str, BackEdge]] = {
    "common": {
        "src/state.py": BackEdge(frozenset({"get_redis_client"}), "fixture"),
    },
}

FIXTURE_DOMAIN_SLICE = replace(
    FIXTURE_SLICE, name="fixture-domain", new_app="dst", model_labels=frozenset()
)


def _retired_module_present(base: Path, module: str) -> bool:
    rel = base / Path(*module.split("."))
    return rel.with_suffix(".py").exists() or (rel.is_dir() and any(rel.rglob("*.py")))


RETIRED_PATHS: tuple[RetiredPaths, ...] = (
    EVENTS_SIGNUPS,
    INTERNAL_CLIENT_DOMAINS,
    INTERNAL_API_SERVER,
    DISCORDBOT_PACKAGES,
)

FIXTURE_RETIRED = RetiredPaths(
    name="fixture-retired",
    retired_modules=frozenset({"fixture_old"}),
    homes={"fixture_old": ("fixture_new",)},
)

FIXTURE_LAYOUT = PackageLayout(
    name="fixture-layout",
    app="fixapp",
    packages=frozenset({"pkg"}),
    root_allowlist=frozenset({"__init__.py", "listed.py"}),
)


def find_retired_path_violations(
    source: str, path: str, records: tuple[RetiredPaths, ...] = RETIRED_PATHS
) -> list[str]:
    tree = ast.parse(source, filename=path)
    found: list[str] = []
    for r in records:
        for module, name, line, _type_checking in _imported(tree, path):
            full = f"{module}.{name}" if name else module
            hit = next(
                (
                    m
                    for m in sorted(r.retired_modules)
                    if _within(module, m) or _within(full, m)
                ),
                None,
            )
            if hit:
                found.append(f"{path}:{line}: [{r.name}] imports retired module {hit}")
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            if node.value in r.preserved_strings:
                continue
            hit = next(
                (m for m in sorted(r.retired_modules) if _within(node.value, m)), None
            )
            if hit:
                found.append(
                    f"{path}:{node.lineno}: [{r.name}] string names retired module "
                    f"{hit}: {node.value!r}"
                )
    return found


def find_present_retired_paths(
    records: tuple[RetiredPaths, ...], base: Path
) -> list[str]:
    return [
        f"[{r.name}] retired module {module} still exists"
        for r in records
        for module in sorted(r.retired_modules)
        if _retired_module_present(base, module)
    ]


def _module_file_exists(base: Path, module: str) -> bool:
    rel = base / Path(*module.split("."))
    return rel.with_suffix(".py").is_file() or (rel / "__init__.py").is_file()


def find_missing_retired_homes(
    records: tuple[RetiredPaths, ...], base: Path
) -> list[str]:
    found: list[str] = []
    for r in records:
        for module in sorted(r.retired_modules - r.homes.keys()):
            found.append(f"[{r.name}] retired module {module} has no homes entry")
        for module, homes in sorted(r.homes.items()):
            if not homes:
                found.append(f"[{r.name}] retired module {module} lists no home")
            for home in homes:
                if not _module_file_exists(base, home):
                    found.append(f"[{r.name}] home {home} of {module} does not exist")
    return found


PLAYBOOK_REGROUPS = "docs/development/app-extraction.md, Intra-app regroups"


def find_unlisted_root_modules(
    layouts: tuple[PackageLayout, ...], base: Path
) -> list[str]:
    return [
        f"[{layout.name}] {layout.app}/{file.name} is not in the root allowlist: "
        f"move it into a package or allowlist it ({PLAYBOOK_REGROUPS})"
        for layout in layouts
        for file in sorted((base / layout.app).glob("*.py"))
        if file.name not in layout.root_allowlist
    ]


def find_non_empty_package_inits(
    layouts: tuple[PackageLayout, ...], base: Path
) -> list[str]:
    found: list[str] = []
    for layout in layouts:
        for package in sorted(layout.packages):
            init = base / layout.app / package / "__init__.py"
            rel = f"{layout.app}/{package}/__init__.py"
            if not init.is_file():
                found.append(f"[{layout.name}] {rel} is missing")
            elif init.stat().st_size:
                found.append(f"[{layout.name}] {rel} must be empty")
    return found


def _package_submodules(base: Path, app: str, package: str) -> frozenset[str]:
    root = base / app / package
    return frozenset(
        child.stem
        for child in root.iterdir()
        if (child.suffix == ".py" and child.name != "__init__.py")
        or (child.is_dir() and (child / "__init__.py").is_file())
    )


def find_package_collision_violations(
    source: str, path: str, layouts: tuple[PackageLayout, ...], base: Path
) -> list[str]:
    tree = ast.parse(source, filename=path)
    found: list[str] = []
    for layout in layouts:
        for package in sorted(layout.packages):
            dotted = f"{layout.app}.{package}"
            submodules = _package_submodules(base, layout.app, package)
            for module, name, line, _type_checking in _imported(tree, path):
                where = f"{path}:{line}: [{layout.name}]"
                if module == layout.app and name == package:
                    found.append(f"{where} imports bare package {dotted}")
                elif name is None and module == dotted:
                    found.append(f"{where} imports bare package {dotted}")
                elif name is None and _within(module, dotted):
                    segment = module.removeprefix(f"{dotted}.").partition(".")[0]
                    if segment not in submodules:
                        found.append(f"{where} {module}: no submodule {segment}")
                elif module == dotted and name not in submodules:
                    found.append(
                        f"{where} from {dotted} import {name}: not a submodule"
                    )
            pattern = re.compile(rf"^{re.escape(dotted)}\.(\w+)")
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                    continue
                match = pattern.match(node.value)
                if match and match.group(1) not in submodules:
                    found.append(
                        f"{path}:{node.lineno}: [{layout.name}] string names no "
                        f"submodule of {dotted}: {node.value!r}"
                    )
    return found


class GuardSelfTests(SimpleTestCase):
    def test_retired_package_with_leftover_py_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            package = base / "pkg"
            package.mkdir()
            (package / "x.py").write_text("")
            self.assertTrue(_retired_module_present(base, "pkg"))

    def test_retired_package_with_only_pycache_absent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cache = base / "pkg" / "__pycache__"
            cache.mkdir(parents=True)
            (cache / "x.cpython-312.pyc").write_bytes(b"")
            self.assertFalse(_retired_module_present(base, "pkg"))

    def violations(self, source: str, path: str) -> list[str]:
        return find_violations(
            source,
            path,
            slices=(FIXTURE_SLICE,),
            back_edges=FIXTURE_EDGES,
            collisions=FIXTURE_COLLISIONS,
        )

    def assertFlagged(self, source: str, path: str) -> None:
        self.assertNotEqual(self.violations(source, path), [], source)

    def assertClean(self, source: str, path: str) -> None:
        self.assertEqual(self.violations(source, path), [], source)

    def ancestry(
        self, source: str, ancestors: set[tuple[str, str]], path: str
    ) -> list[str]:
        return find_migration_ancestry_violations(
            (FIXTURE_SLICE,), [(path, source)], lambda _key: ancestors
        )

    def test_redefinition_in_old_module(self) -> None:
        self.assertFlagged("class Moved:\n    pass\n", "src/models.py")
        self.assertFlagged("def MovedView():\n    pass\n", "src/views.py")
        self.assertFlagged("MovedView = object\n", "src/views.py")
        self.assertClean("class Other:\n    pass\n", "src/models.py")
        self.assertClean("class Moved:\n    pass\n", "dst/models.py")

    def test_absolute_import_through_old_module(self) -> None:
        self.assertFlagged("from src.models import Moved\n", "src/views.py")
        self.assertClean("from dst.models import Moved\n", "dst/views.py")
        self.assertClean("from src.models import Other\n", "src/views.py")

    def test_import_via_non_source_old_module_flagged(self) -> None:
        moved_slice = replace(
            FIXTURE_SLICE,
            moved=frozenset({("org.permissions", "f")}),
        )
        self.assertNotEqual(
            find_violations(
                "from org.permissions import f\n", "x/y.py", slices=(moved_slice,)
            ),
            [],
        )
        self.assertEqual(
            find_violations(
                "from user.permissions import f\n", "x/y.py", slices=(moved_slice,)
            ),
            [],
        )

    def test_relative_import_through_old_module(self) -> None:
        self.assertFlagged("from .models import Moved\n", "src/views.py")
        self.assertFlagged("from ..models import Moved\n", "src/views/foo.py")
        self.assertFlagged("from .views import MovedView\n", "src/__init__.py")
        self.assertClean("from .models import Other\n", "src/views.py")

    def test_retired_module_import(self) -> None:
        self.assertFlagged("import src.old\n", "tests/test_x.py")
        self.assertFlagged("from src import old\n", "tests/test_x.py")
        self.assertFlagged("from src.old import thing\n", "x.py")
        self.assertClean("from src import other\n", "tests/test_x.py")

    def test_patch_string_back_doors(self) -> None:
        self.assertFlagged('patch("src.models.Moved")\n', "x.py")
        self.assertFlagged('patch("src.views.MovedView.get")\n', "x.py")
        self.assertFlagged('patch("src.old.thing")\n', "x.py")
        self.assertFlagged('ForeignKey("src.Moved")\n', "x.py")
        self.assertFlagged('apps.get_model("SRC.moved")\n', "x.py")
        self.assertClean('patch("dst.models.Moved")\n', "x.py")
        self.assertClean('ForeignKey("dst.Moved")\n', "x.py")
        self.assertClean('patch("src.models.Other")\n', "x.py")

    def test_back_edge_unlisted_file(self) -> None:
        self.assertFlagged("from dst.models import Moved\n", "src/views/foo.py")
        self.assertFlagged("import dst.models\n", "src/views/foo.py")

    def test_back_edge_listed_file_unlisted_name(self) -> None:
        self.assertFlagged("from dst.models import Other\n", "src/state.py")
        self.assertClean("from dst.models import Moved\n", "src/state.py")

    def test_back_edge_stale_listed_name(self) -> None:
        observed: dict[str, dict[str, set[str]]] = {"dst": {}}
        self.assertNotEqual(find_stale_back_edges(observed, FIXTURE_EDGES), [])
        observed = {"dst": {"src/state.py": {"Moved"}, "src/models.py": {"Moved"}}}
        self.assertEqual(find_stale_back_edges(observed, FIXTURE_EDGES), [])

    def test_collect_back_edges_reports_observed_names(self) -> None:
        source = "from dst.models import Moved\nimport dst.views\n"
        self.assertEqual(
            collect_back_edges(source, "src/state.py", slices=(FIXTURE_SLICE,)),
            {"dst": {"Moved", "dst.views"}},
        )
        self.assertEqual(
            collect_back_edges(source, "src/tests/test_x.py", slices=(FIXTURE_SLICE,)),
            {},
        )

    def test_same_name_in_other_module_not_flagged(self) -> None:
        self.assertClean("from src.client import Moved\n", "x.py")
        self.assertClean('patch("src.client.Moved")\n', "x.py")

    def test_back_edge_names_not_reexported(self) -> None:
        self.assertFlagged("from src.state import Moved\n", "other/x.py")
        self.assertFlagged("from .state import Moved\n", "src/x.py")
        self.assertClean("from src.state import helper\n", "other/x.py")
        self.assertClean("from dst.models import Moved\n", "src/state.py")

    def test_test_modules_exempt_from_back_edges(self) -> None:
        self.assertClean("from dst.models import Moved\n", "src/tests/test_x.py")
        self.assertClean("from dst.models import Moved\n", "src/test_x.py")

    def test_non_source_app_files_exempt_from_back_edges(self) -> None:
        self.assertClean("from dst.models import Moved\n", "other/models.py")

    def test_type_only_name_allowed_under_type_checking(self) -> None:
        self.assertClean(
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    from dst.models import Moved\n",
            "src/models.py",
        )
        self.assertClean(
            "import typing\nif typing.TYPE_CHECKING:\n    from dst.models import Moved\n",
            "src/models.py",
        )

    def test_type_only_name_flagged_at_runtime(self) -> None:
        self.assertFlagged("from dst.models import Moved\n", "src/models.py")
        self.assertFlagged(
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    from dst.models import Moved\n"
            "else:\n"
            "    from dst.models import Moved\n",
            "src/models.py",
        )
        self.assertFlagged(
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    pass\n"
            "from dst.models import Moved\n",
            "src/models.py",
        )

    def test_back_edge_reasons_non_empty(self) -> None:
        for new_app, files in ALLOWED_BACK_EDGES.items():
            for path, edge in files.items():
                with self.subTest(new_app=new_app, path=path):
                    self.assertTrue(edge.reason.strip())
                    self.assertTrue(edge.names)
                    self.assertLessEqual(edge.type_only, edge.names)

    def test_migration_ancestry_flags_non_ancestor(self) -> None:
        for source in (
            'Moved = apps.get_model("src", "Moved")\n',
            'Moved = apps.get_model("src.Moved")\n',
            'field = ForeignKey(to="src.moved")\n',
        ):
            with self.subTest(source=source):
                self.assertNotEqual(
                    self.ancestry(
                        source, {("src", "0001_initial")}, FIXTURE_MIGRATION_PATH
                    ),
                    [],
                )

    def test_migration_ancestry_accepts_ancestor(self) -> None:
        for source in (
            'Moved = apps.get_model("src", "Moved")\n',
            'Moved = apps.get_model("src.Moved")\n',
            'field = ForeignKey(to="src.moved")\n',
        ):
            with self.subTest(source=source):
                self.assertEqual(
                    self.ancestry(source, {FIXTURE_MIGRATION}, FIXTURE_MIGRATION_PATH),
                    [],
                )

    def test_migration_ancestry_ignores_unrelated_and_source_app(self) -> None:
        self.assertEqual(
            self.ancestry(
                'apps.get_model("src", "Other")\n', set(), FIXTURE_MIGRATION_PATH
            ),
            [],
        )
        self.assertEqual(
            self.ancestry(
                'apps.get_model("dst", "Moved")\n', set(), FIXTURE_MIGRATION_PATH
            ),
            [],
        )
        self.assertEqual(
            self.ancestry(
                'apps.get_model("src", "Moved")\n', set(), "src/migrations/0003_x.py"
            ),
            [],
        )

    def test_migration_ancestry_checks_new_app_migrations(self) -> None:
        path = "dst/migrations/0003_x.py"
        source = 'apps.get_model("src", "Moved")\n'
        violations = self.ancestry(source, set(), path)
        self.assertEqual(len(violations), 1)
        self.assertIn(path, violations[0])
        self.assertEqual(self.ancestry(source, {("dst", "0003_x")}, path), [])

    def test_migration_ancestry_flags_squashed_move(self) -> None:
        squashed = replace(FIXTURE_SLICE, move_migration=None)
        violations = find_migration_ancestry_violations(
            (squashed,),
            [(FIXTURE_MIGRATION_PATH, 'apps.get_model("src", "Moved")\n')],
            lambda _key: {FIXTURE_MIGRATION},
        )
        self.assertEqual(len(violations), 1)
        self.assertIn("0.24.0 squash", violations[0])

    def unlisted_retired_defs(
        self, source: str, homes: dict[str, str | None] | None = None
    ) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "dst").mkdir()
            (Path(tmp) / "dst" / "old.py").write_text(source)
            return find_unlisted_retired_defs(
                (FIXTURE_SLICE,), Path(tmp), homes or {}, frozenset()
            )

    def test_retired_module_def_missing_from_moved(self) -> None:
        found = self.unlisted_retired_defs("class Moved:\n    pass\n")
        self.assertEqual(found, ["[fixture] src.old.Moved missing from moved"])

    def test_retired_module_home_not_found(self) -> None:
        found = self.unlisted_retired_defs("", {"src.old": "dst.renamed"})
        self.assertEqual(len(found), 1)
        self.assertIn("RETIRED_MODULE_HOMES", found[0])

    def test_retired_module_renamed_in_source_app_skipped(self) -> None:
        found = self.unlisted_retired_defs(
            "def gone() -> None: ...\n", {"src.old": None}
        )
        self.assertEqual(found, [])

    def test_two_argument_get_model(self) -> None:
        self.assertFlagged('apps.get_model("src", "Moved")\n', "x.py")
        self.assertFlagged('apps.get_model("src", "moved")\n', "src/signals.py")
        self.assertFlagged('get_model("src", "Moved")\n', "x.py")
        self.assertClean('apps.get_model("dst", "Moved")\n', "x.py")
        self.assertClean('apps.get_model("src", "Other")\n', "x.py")

    def test_migration_code_exempt_from_lazy_labels(self) -> None:
        for path in (
            "src/migrations/0003_x.py",
            "other/migrations/0003_x.py",
            "other/tests/test_x_migration.py",
        ):
            with self.subTest(path=path):
                self.assertClean('apps.get_model("src", "Moved")\n', path)
                self.assertClean('apps.get_model("src.Moved")\n', path)
                self.assertFlagged('patch("src.models.Moved")\n', path)
        self.assertFlagged('apps.get_model("src", "Moved")\n', "other/tests/test_x.py")

    def test_redefinition_in_new_module(self) -> None:
        self.assertFlagged("class Moved(models.Model):\n    pass\n", "src/new.py")
        self.assertFlagged("def MovedView():\n    pass\n", "src/views/extra.py")
        self.assertFlagged("async def MovedView():\n    pass\n", "src/tests/test_x.py")
        self.assertClean("class Moved:\n    pass\n", "other/new.py")
        self.assertClean("class Moved:\n    pass\n", "dst/new.py")
        self.assertClean(
            "class Other:\n    def Moved(self):\n        pass\n", "src/new.py"
        )

    def test_allowlisted_name_collision(self) -> None:
        self.assertClean("def MovedView():\n    pass\n", "src/client.py")
        self.assertFlagged("class Moved:\n    pass\n", "src/client.py")
        self.assertFlagged("def MovedView():\n    pass\n", "src/other.py")

    def test_name_collision_reasons_non_empty(self) -> None:
        for (path, name), reason in ALLOWED_NAME_COLLISIONS.items():
            with self.subTest(path=path, name=name):
                self.assertTrue(reason.strip())

    def test_label_reference_matches_through_model_string(self) -> None:
        self.assertFlagged(
            'm2m_changed.connect(f, sender="src.Moved_members")\n', "x.py"
        )
        self.assertFlagged('SENDER = "SRC.moved_users"\n', "x.py")
        self.assertClean('SENDER = "dst.Moved_members"\n', "x.py")
        self.assertTrue(_is_label_reference("app.Team_members", "app", "team"))

    def test_label_reference_matches_dotted_field_key(self) -> None:
        self.assertFlagged('EXCLUDED = {"src.Moved.team"}\n', "x.py")
        self.assertClean('EXCLUDED = {"dst.Moved.team"}\n', "x.py")
        self.assertTrue(_is_label_reference("app.TeamLog.team", "app", "teamlog"))

    def test_label_reference_rejects_near_miss(self) -> None:
        self.assertClean('LABEL = "src.movedx"\n', "x.py")
        self.assertClean('LABEL = "src.Movedx.team"\n', "x.py")
        self.assertClean('LABEL = "src.mov"\n', "x.py")
        self.assertFalse(_is_label_reference("app.teamlogx", "app", "teamlog"))

    def command_violations(self, source: str, path: str) -> list[str]:
        command_slice = replace(
            FIXTURE_SLICE,
            moved=FIXTURE_SLICE.moved | {("src.old", "Command")},
        )
        return find_violations(
            source, path, slices=(command_slice,), back_edges={}, collisions={}
        )

    def test_command_in_source_app_command_module_not_flagged(self) -> None:
        source = "class Command(BaseCommand):\n    pass\n"
        self.assertEqual(
            self.command_violations(source, "src/management/commands/x.py"), []
        )

    def test_command_outside_command_module_still_flagged(self) -> None:
        source = "class Command(BaseCommand):\n    pass\n"
        self.assertNotEqual(self.command_violations(source, "src/x.py"), [])
        self.assertNotEqual(self.command_violations(source, "src/management/x.py"), [])

    def test_split_retirement_cross_app_names_listed_same_app_names_not(
        self,
    ) -> None:
        split = replace(
            FIXTURE_SLICE,
            moved=frozenset({("src.old", "to_new_app"), ("src.old", "to_third_app")}),
        )

        def violations(source: str, path: str) -> list[str]:
            return find_violations(
                source, path, slices=(split,), back_edges={}, collisions={}
            )

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "dst").mkdir()
            (Path(tmp) / "dst" / "old.py").write_text("def to_new_app() -> None: ...\n")
            self.assertEqual(
                find_unlisted_retired_defs((split,), Path(tmp), {}, frozenset()), []
            )
        self.assertEqual(violations("def stays() -> None: ...\n", "src/renamed.py"), [])
        self.assertEqual(
            violations("def to_third_app() -> None: ...\n", "other/thing.py"), []
        )
        self.assertEqual(violations("from src.renamed import stays\n", "x.py"), [])
        self.assertEqual(
            violations("from other.thing import to_third_app\n", "x.py"), []
        )
        self.assertNotEqual(violations("from src.old import stays\n", "x.py"), [])
        self.assertNotEqual(
            violations("def to_third_app() -> None: ...\n", "src/renamed.py"), []
        )

    def retired_path_violations(self, source: str, path: str) -> list[str]:
        return find_retired_path_violations(source, path, records=(FIXTURE_RETIRED,))

    def test_retired_paths_flags_import(self) -> None:
        for source in (
            "from fixture_old import x\n",
            "import fixture_old\n",
            "from fixture_old.sub import x\n",
        ):
            with self.subTest(source=source):
                found = self.retired_path_violations(source, "x.py")
                self.assertEqual(len(found), 1, found)
                self.assertIn("fixture_old", found[0])
        self.assertEqual(
            self.retired_path_violations("from fixture_new import x\n", "x.py"), []
        )
        self.assertEqual(
            self.retired_path_violations("from fixture_older import x\n", "x.py"), []
        )

    def test_retired_paths_flags_patch_string(self) -> None:
        found = self.retired_path_violations('patch("fixture_old.x")\n', "x.py")
        self.assertEqual(len(found), 1, found)
        self.assertIn("fixture_old", found[0])
        self.assertEqual(
            self.retired_path_violations('patch("fixture_new.x")\n', "x.py"), []
        )
        self.assertEqual(
            self.retired_path_violations('log("fixture_old_event")\n', "x.py"), []
        )

    def test_retired_paths_preserved_string_is_exact(self) -> None:
        record = replace(
            FIXTURE_RETIRED, preserved_strings=frozenset({"fixture_old.task"})
        )
        source = (
            'name = "fixture_old.task"\n'
            'patch("fixture_old.settings")\n'
            "from fixture_old import task\n"
        )
        found = find_retired_path_violations(source, "x.py", (record,))
        self.assertEqual(len(found), 2, found)
        self.assertFalse(any("'fixture_old.task'" in f for f in found), found)

    def test_retired_paths_flags_present_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "fixture_new.py").write_text("")
            self.assertEqual(find_present_retired_paths((FIXTURE_RETIRED,), base), [])
            (base / "fixture_old.py").write_text("")
            found = find_present_retired_paths((FIXTURE_RETIRED,), base)
            self.assertEqual(len(found), 1, found)
            self.assertIn("fixture_old", found[0])

    def test_retired_paths_flags_missing_home(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            found = find_missing_retired_homes((FIXTURE_RETIRED,), base)
            self.assertEqual(len(found), 1, found)
            self.assertIn("fixture_new", found[0])
            package = base / "fixture_new"
            package.mkdir()
            (package / "__init__.py").write_text("")
            self.assertEqual(find_missing_retired_homes((FIXTURE_RETIRED,), base), [])

    def test_discordbot_packages_record_is_complete(self) -> None:
        self.assertEqual(len(DISCORDBOT_PACKAGES.retired_modules), 33)
        self.assertEqual(
            set(DISCORDBOT_PACKAGES.homes), DISCORDBOT_PACKAGES.retired_modules
        )

    def fixture_app(self, base: Path) -> Path:
        package = base / "fixapp" / "pkg"
        package.mkdir(parents=True)
        (base / "fixapp" / "__init__.py").write_text("")
        (package / "__init__.py").write_text("")
        (package / "real.py").write_text("")
        return package

    def collisions(self, source: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.fixture_app(base)
            return find_package_collision_violations(
                source, "fixapp/x.py", (FIXTURE_LAYOUT,), base
            )

    def test_layout_flags_unlisted_root_module(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.fixture_app(base)
            (base / "fixapp" / "listed.py").write_text("")
            self.assertEqual(find_unlisted_root_modules((FIXTURE_LAYOUT,), base), [])
            (base / "fixapp" / "stray.py").write_text("")
            found = find_unlisted_root_modules((FIXTURE_LAYOUT,), base)
            self.assertEqual(len(found), 1, found)
            self.assertIn("stray.py", found[0])
            self.assertIn("Intra-app regroups", found[0])

    def test_layout_flags_non_empty_init(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            package = self.fixture_app(base)
            self.assertEqual(find_non_empty_package_inits((FIXTURE_LAYOUT,), base), [])
            (package / "__init__.py").write_text("x = 1\n")
            found = find_non_empty_package_inits((FIXTURE_LAYOUT,), base)
            self.assertEqual(len(found), 1, found)
            self.assertIn("fixapp/pkg/__init__.py", found[0])
            (package / "__init__.py").unlink()
            found = find_non_empty_package_inits((FIXTURE_LAYOUT,), base)
            self.assertEqual(len(found), 1, found)
            self.assertIn("fixapp/pkg/__init__.py", found[0])

    def test_layout_flags_bare_package_import(self) -> None:
        self.assertEqual(
            len(self.collisions("from fixapp import pkg\nimport fixapp.pkg\n")), 2
        )
        self.assertEqual(
            len(self.collisions("from . import pkg\n")), 1, "relative form"
        )
        self.assertEqual(
            self.collisions("from fixapp.pkg import real\nimport fixapp.pkg.real\n"),
            [],
        )
        self.assertEqual(self.collisions("from fixapp import other\n"), [])

    def test_layout_flags_non_submodule_from_import(self) -> None:
        source = (
            "from typing import TYPE_CHECKING\n"
            "def f() -> None:\n"
            "    from fixapp.pkg import send_dm\n"
            "if TYPE_CHECKING:\n"
            "    from fixapp.pkg import Thing\n"
        )
        found = self.collisions(source)
        self.assertEqual(len(found), 2, found)
        self.assertIn("send_dm", found[0])
        self.assertIn("Thing", found[1])

    def test_layout_flags_stale_patch_string(self) -> None:
        found = self.collisions('patch("fixapp.pkg.send_dm")\n')
        self.assertEqual(len(found), 1, found)
        self.assertIn("fixapp.pkg.send_dm", found[0])
        self.assertEqual(self.collisions('patch("fixapp.pkg.real.send_dm")\n'), [])
        self.assertEqual(self.collisions('log("fixapp.pkg_event")\n'), [])

    def test_layout_reads_sub_packages_as_submodules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            package = self.fixture_app(base)
            (package / "nested").mkdir()
            (package / "nested" / "__init__.py").write_text("")
            self.assertEqual(
                find_package_collision_violations(
                    "from fixapp.pkg import nested\n",
                    "fixapp/x.py",
                    (FIXTURE_LAYOUT,),
                    base,
                ),
                [],
            )

    def registration(
        self,
        target: MovedSlice,
        model_apps: frozenset[str] = frozenset({"src", "dst"}),
        installed_apps: frozenset[str] = frozenset({"src", "dst"}),
        present: frozenset[str] = frozenset({"common", "dst"}),
    ) -> list[str]:
        return find_registration_violations(
            (target,), model_apps, installed_apps, lambda name: name in present
        )

    def test_package_only_classification(self) -> None:
        self.assertEqual(PACKAGE_ONLY_TARGETS, frozenset({"common"}))

    def test_package_only_target_unregistered_and_importable(self) -> None:
        self.assertEqual(self.registration(FIXTURE_UTILITY_SLICE), [])

    def test_package_only_target_rejects_model_state(self) -> None:
        for field, value in (
            ("model_labels", frozenset({"thing"})),
            ("cached_labels", frozenset({"thing"})),
            ("move_migration", ("common", "0001_initial")),
        ):
            with self.subTest(field=field):
                bad = replace(FIXTURE_UTILITY_SLICE, **{field: value})
                self.assertNotEqual(self.registration(bad), [])

    def test_package_only_target_rejects_registration_or_missing_package(
        self,
    ) -> None:
        with self.subTest(registered="model_apps"):
            self.assertNotEqual(
                self.registration(
                    FIXTURE_UTILITY_SLICE, model_apps=frozenset({"src", "common"})
                ),
                [],
            )
        with self.subTest(registered="installed_apps"):
            self.assertNotEqual(
                self.registration(
                    FIXTURE_UTILITY_SLICE, installed_apps=frozenset({"src", "common"})
                ),
                [],
            )
        with self.subTest(missing=True):
            self.assertNotEqual(
                self.registration(FIXTURE_UTILITY_SLICE, present=frozenset()), []
            )

    def test_arbitrary_model_less_target_still_requires_registration(self) -> None:
        unclassified = replace(
            FIXTURE_UTILITY_SLICE, new_app="helpers", back_edge_modules=None
        )
        self.assertNotEqual(self.registration(unclassified), [])
        self.assertNotEqual(
            self.registration(
                unclassified,
                model_apps=frozenset({"src"}),
                installed_apps=frozenset({"src", "helpers"}),
                present=frozenset({"helpers"}),
            ),
            [],
        )

    def test_domain_registration_unchanged(self) -> None:
        self.assertEqual(self.registration(FIXTURE_DOMAIN_SLICE), [])
        self.assertNotEqual(
            self.registration(FIXTURE_DOMAIN_SLICE, model_apps=frozenset({"src"})),
            [],
        )

    def test_back_edge_modules_only_on_package_only_targets(self) -> None:
        for scope in (frozenset(), _FIXTURE_HELPER_MODULES):
            with self.subTest(scope=scope):
                scoped = replace(FIXTURE_DOMAIN_SLICE, back_edge_modules=scope)
                self.assertTrue(
                    any("back_edge_modules" in v for v in self.registration(scoped))
                )
        self.assertEqual(self.registration(FIXTURE_DOMAIN_SLICE), [])

    def test_empty_back_edge_scope_flags_reexport_through_source_app(self) -> None:
        empty = replace(FIXTURE_UTILITY_SLICE, back_edge_modules=frozenset())
        kw = {"slices": (empty,), "back_edges": {}, "collisions": {}}
        for src in (
            "from src.anything import get_redis_client\n",
            "X = 'src.state.get_redis_client'\n",
        ):
            with self.subTest(src=src):
                self.assertNotEqual(find_violations(src, "other/x.py", **kw), [])
        self.assertEqual(
            find_violations(
                "from src.anything import get_redis_client\n", "common/x.py", **kw
            ),
            [],
        )
        self.assertEqual(
            find_violations(
                "from elsewhere.mod import get_redis_client\n", "other/x.py", **kw
            ),
            [],
        )

    def test_scoped_back_edge_slice_has_no_reexport_rule(self) -> None:
        self.assertEqual(
            find_violations(
                "from src.anything import get_redis_client\n",
                "other/x.py",
                slices=(FIXTURE_UTILITY_SLICE,),
                back_edges={},
                collisions={},
            ),
            [],
        )

    def test_web_only_registration_unchanged(self) -> None:
        def web_only(model_apps: frozenset[str]) -> list[str]:
            return find_registration_violations(
                (FIXTURE_DOMAIN_SLICE,),
                model_apps,
                frozenset({"src", "dst"}),
                lambda _name: True,
            )

        with patch(f"{__name__}.WEB_ONLY_APPS", frozenset({"dst"})):
            self.assertEqual(web_only(frozenset({"src"})), [])
            self.assertNotEqual(web_only(frozenset({"src", "dst"})), [])
            self.assertNotEqual(
                self.registration(
                    FIXTURE_DOMAIN_SLICE,
                    model_apps=frozenset({"src"}),
                    installed_apps=frozenset({"src"}),
                ),
                [],
            )

    def utility_violations(
        self,
        source: str,
        path: str,
        target: MovedSlice = FIXTURE_UTILITY_SLICE,
        edges: dict[str, dict[str, BackEdge]] = FIXTURE_UTILITY_EDGES,
    ) -> list[str]:
        return find_violations(
            source, path, slices=(target,), back_edges=edges, collisions={}
        )

    def test_scoped_helper_imports_flagged(self) -> None:
        for source in (
            "from common.redis_keys import namespaced_key\n",
            "import common.redis_keys\n",
            "from common import redis_client\n",
            "from common import redis_keys as keys\n",
        ):
            with self.subTest(source=source):
                self.assertNotEqual(self.utility_violations(source, "src/views.py"), [])

    def test_scoped_collection_reports_helper_edges(self) -> None:
        collect = partial(collect_back_edges, slices=(FIXTURE_UTILITY_SLICE,))
        self.assertEqual(
            collect(
                "from common.redis_client import get_redis_client\n", "src/state.py"
            ),
            {"common": {"get_redis_client"}},
        )
        self.assertEqual(
            collect("import common.redis_keys\n", "src/state.py"),
            {"common": {"common.redis_keys"}},
        )
        self.assertEqual(
            collect("from common import redis_client\n", "src/state.py"),
            {"common": {"redis_client"}},
        )

    def test_allowlisted_scoped_edge_clean(self) -> None:
        self.assertEqual(
            self.utility_violations(
                "from common.redis_client import get_redis_client\n", "src/state.py"
            ),
            [],
        )
        self.assertNotEqual(
            self.utility_violations(
                "from common import redis_client\n", "src/state.py"
            ),
            [],
        )

    def test_unrelated_common_imports_unaffected(self) -> None:
        for source in (
            "from common.game import GameType\n",
            "import common.game\n",
            "from common import game\n",
            "import common\n",
        ):
            with self.subTest(source=source):
                self.assertEqual(self.utility_violations(source, "src/views.py"), [])
                self.assertEqual(
                    collect_back_edges(
                        source, "src/state.py", slices=(FIXTURE_UTILITY_SLICE,)
                    ),
                    {},
                )

    def test_relative_imports_resolve_against_scope(self) -> None:
        inside = replace(FIXTURE_UTILITY_SLICE, source_app="common", moved=frozenset())
        for source in (
            "from .redis_client import get_redis_client\n",
            "from . import redis_keys\n",
            "from ..redis_keys import namespaced_key\n",
        ):
            path = "common/sub/x.py" if source.startswith("from ..") else "common/x.py"
            with self.subTest(source=source):
                self.assertNotEqual(
                    self.utility_violations(source, path, target=inside, edges={}), []
                )
        self.assertEqual(
            self.utility_violations(
                "from .game import GameType\n", "common/x.py", target=inside, edges={}
            ),
            [],
        )

    def test_default_scope_counts_all_package_imports(self) -> None:
        package_wide = replace(FIXTURE_UTILITY_SLICE, back_edge_modules=None)
        self.assertEqual(
            collect_back_edges(
                "from common.game import GameType\n",
                "src/state.py",
                slices=(package_wide,),
            ),
            {"common": {"GameType"}},
        )
        self.assertNotEqual(
            self.utility_violations(
                "from common.game import GameType\n", "src/views.py", package_wide
            ),
            [],
        )

    def test_helper_reexport_forbidden_downstream(self) -> None:
        self.assertNotEqual(
            self.utility_violations(
                "from src.state import get_redis_client\n", "other/x.py"
            ),
            [],
        )
        self.assertNotEqual(
            self.utility_violations(
                "from .state import get_redis_client\n", "src/x.py"
            ),
            [],
        )
        self.assertEqual(
            self.utility_violations("from src.models import GameType\n", "other/x.py"),
            [],
        )
        self.assertEqual(
            self.utility_violations("from src.state import GameType\n", "other/x.py"),
            [],
        )

    def test_old_helper_modules_and_strings_flagged(self) -> None:
        for source, path in (
            ("from src.redis_client import get_redis_client\n", "other/x.py"),
            ("import src.redis_keys\n", "other/x.py"),
            ("from src import redis_client\n", "other/tests/test_x.py"),
            ('patch("src.redis_client._clients")\n', "other/tests/test_x.py"),
            ('patch("src.redis_keys.settings")\n', "other/tests/test_x.py"),
            ("def get_redis_client() -> None: ...\n", "src/redis_client.py"),
            ("def namespaced_key() -> None: ...\n", "src/other.py"),
        ):
            with self.subTest(source=source):
                self.assertNotEqual(self.utility_violations(source, path), [])
        self.assertEqual(
            self.utility_violations('patch("common.redis_client._clients")\n', "x.py"),
            [],
        )


class AppBoundaryTests(SimpleTestCase):
    base: Path = settings.BASE_DIR_PATH

    def test_no_moved_code_reachable_through_source_app(self) -> None:
        violations: list[str] = []
        observed: dict[str, dict[str, set[str]]] = {}
        for file, rel in _python_files(self.base):
            source = file.read_text()
            violations.extend(find_violations(source, rel))
            for new_app, names in collect_back_edges(source, rel).items():
                observed.setdefault(new_app, {})[rel] = names
        violations.extend(find_stale_back_edges(observed))
        self.assertEqual(violations, [])

    def test_internal_api_auth_import_from_app_is_a_back_edge(self) -> None:
        self.assertNotEqual(
            find_violations(
                "from common.internal_api.auth import IsInternalService\n",
                "app/views/x.py",
                slices=(INTERNAL_API_AUTH,),
                back_edges={},
                collisions={},
            ),
            [],
        )
        self.assertNotIn("common", ALLOWED_BACK_EDGES)

    def test_cache_utils_retired_and_not_reexported_through_app(self) -> None:
        kw = dict(slices=(CACHE_UTILS,), back_edges={}, collisions={})
        self.assertEqual(
            collect_back_edges(
                "from common.cache_utils import invalidate_after_commit\n",
                "app/models.py",
                slices=(CACHE_UTILS,),
            ),
            {},
        )
        for source, path in (
            ("from app.cache_utils import invalidate_obj\n", "org/x.py"),
            ("p = 'app.cache_utils._cacheops_invalidate_obj'\n", "org/tests/x.py"),
            ("from app.models import invalidate_after_commit\n", "org/x.py"),
            ("p = 'app.models.invalidate_after_commit'\n", "org/tests/x.py"),
        ):
            with self.subTest(source=source, path=path):
                self.assertNotEqual(find_violations(source, path, **kw), [])
        for source, path in (
            ("from user.steam_accounts import invalidate_after_commit\n", "org/x.py"),
            ("p = 'user.steam_accounts.invalidate_after_commit'\n", "app/tests/x.py"),
            ((self.base / "app/models.py").read_text(), "app/models.py"),
        ):
            with self.subTest(path=path):
                self.assertEqual(find_violations(source, path, **kw), [])

    def test_name_collisions_not_stale(self) -> None:
        moved = {name for s in MOVED_SLICES for _old, name in s.moved}
        for path, name in ALLOWED_NAME_COLLISIONS:
            with self.subTest(path=path, name=name):
                self.assertIn(name, moved)
                tree = ast.parse((self.base / path).read_text(), filename=path)
                self.assertIn(name, {defined for defined, _ in _top_level_defs(tree)})

    def test_walk_covers_the_tree(self) -> None:
        rels = {rel for _file, rel in _python_files(self.base)}
        self.assertIn("app/models.py", rels)
        self.assertIn("draft/models/hero.py", rels)
        self.assertIn("draft/models/team.py", rels)
        self.assertIn("org/permissions.py", rels)
        self.assertIn("user/permissions.py", rels)
        self.assertIn("backend/settings.py", rels)
        self.assertIn("config/celery_light.py", rels)
        self.assertIn("org/models.py", rels)
        self.assertIn("league/permissions.py", rels)
        self.assertIn("league/models.py", rels)
        self.assertIn("league/models_rating.py", rels)
        self.assertIn("tournament/permissions.py", rels)
        self.assertIn("tournament/views/team.py", rels)
        self.assertIn("tournament/consumers.py", rels)
        self.assertIn("tournament/models/team.py", rels)
        self.assertIn("events/models/config.py", rels)
        self.assertIn("events/models/event.py", rels)
        self.assertIn("events/models/signups.py", rels)
        self.assertIn("events/models/ready_check.py", rels)
        self.assertNotIn(GUARD_FILE, rels)
        self.assertFalse(any("/migrations/" in rel for rel in rels))

    def test_retired_modules_are_gone(self) -> None:
        for s in MOVED_SLICES:
            for module in s.retired_modules:
                with self.subTest(module=module):
                    self.assertFalse(_retired_module_present(self.base, module))

    def test_no_import_or_string_reaches_retired_path(self) -> None:
        violations: list[str] = []
        for file, rel in _python_files(self.base):
            violations.extend(find_retired_path_violations(file.read_text(), rel))
        self.assertEqual(violations, [])

    def test_retired_paths_are_gone(self) -> None:
        self.assertEqual(find_present_retired_paths(RETIRED_PATHS, self.base), [])

    def test_retired_path_homes_exist(self) -> None:
        self.assertEqual(find_missing_retired_homes(RETIRED_PATHS, self.base), [])

    def test_package_layout_root_is_allowlisted(self) -> None:
        self.assertEqual(find_unlisted_root_modules(PACKAGE_LAYOUTS, self.base), [])

    def test_package_inits_are_empty(self) -> None:
        self.assertEqual(find_non_empty_package_inits(PACKAGE_LAYOUTS, self.base), [])

    def test_no_package_collision_references(self) -> None:
        violations: list[str] = []
        for file, rel in _python_files(self.base):
            violations.extend(
                find_package_collision_violations(
                    file.read_text(), rel, PACKAGE_LAYOUTS, self.base
                )
            )
        self.assertEqual(violations, [])

    def test_retired_module_defs_listed_in_moved(self) -> None:
        self.assertEqual(find_unlisted_retired_defs(MOVED_SLICES, self.base), [])

    def test_new_apps_registered(self) -> None:
        model_labels = frozenset(entry.split(".")[0] for entry in MODEL_APPS)
        installed_labels = frozenset(
            entry.split(".")[0] for entry in settings.INSTALLED_APPS
        )
        self.assertEqual(
            find_registration_violations(
                MOVED_SLICES, model_labels, installed_labels, _package_exists
            ),
            [],
        )

    def test_no_cacheops_key_for_moved_models(self) -> None:
        keys = {key.casefold() for key in settings.CACHEOPS}
        for s in MOVED_SLICES:
            for label in s.model_labels:
                with self.subTest(label=label):
                    self.assertNotIn(f"{s.source_app}.{label}", keys)

    def test_new_cacheops_keys_present(self) -> None:
        for s in MOVED_SLICES:
            for label in s.cached_labels:
                with self.subTest(label=label):
                    self.assertIn(f"{s.new_app}.{label}", settings.CACHEOPS)

    def test_cross_app_migrations_precede_move(self) -> None:
        graph = MigrationLoader(None, ignore_no_migrations=True).graph
        files = list(_migration_files(self.base))
        self.assertTrue(files)
        violations = find_migration_ancestry_violations(
            MOVED_SLICES, files, lambda key: set(graph.forwards_plan(key))
        )
        self.assertEqual(violations, [])

    def test_moved_models_keep_their_tables(self) -> None:
        for s in MOVED_SLICES:
            for label in s.model_labels:
                with self.subTest(label=label):
                    model = apps.get_model(s.new_app, label)
                    self.assertEqual(model._meta.app_label, s.new_app)
                    self.assertEqual(model._meta.db_table, f"{s.source_app}_{label}")
