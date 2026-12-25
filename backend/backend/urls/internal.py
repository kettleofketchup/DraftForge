from django.urls import include, path

from app.views.internal import sweep_stale_discord_leases
from discordbot.internal_event_views import (
    clear_event_signup_state,
    create_discord_event_log,
    create_event_dm,
    create_or_update_announcement,
    create_or_update_signup_message,
    get_discord_event_state,
    get_or_create_discord_event,
    get_sync_discord_state,
    update_discord_event,
    update_event_dm,
)
from discordbot.internal_message_log_views import (
    check_message_log_exists,
    claim_discord_message_log,
    create_discord_message_log,
    finalize_discord_message_log,
    search_message_logs,
)
from discordbot.internal_signup_delivery_views import (
    begin_signup_delivery,
    complete_signup_delivery,
    mark_signup_delivery_sending,
    signup_delivery_blocked,
)
from events.signups.views_records import (
    InternalSignupLedgerView,
    InternalSignupRecordsView,
    internal_signup_records_purge,
)
from events.views.internal import (
    auto_close_event,
    generate_repeater_events,
    get_active_repeaters,
    get_due_scheduled_events,
    get_event_for_task,
    get_repeater_subscribers,
    transition_event_state,
    update_scheduled_event,
)
from tournament.views.internal import (
    create_tournament_log,
    get_match_participants,
    get_tournament_for_task,
    get_tournament_participants,
    update_tournament_log,
)
from user.internal.avatar import (
    bulk_update_user_avatars,
    list_discord_guild_ids,
    list_discord_linked_users,
    list_users_for_avatar_check,
    update_user_avatar,
)
from user.internal.discord_names import (
    bulk_update_member_names,
    list_discord_name_sync_targets,
)

urlpatterns = [
    path("api/internal/discord/message-log/", create_discord_message_log),
    path("api/internal/discord/message-log/claim/", claim_discord_message_log),
    path(
        "api/internal/discord/signup-delivery/begin/",
        begin_signup_delivery,
    ),
    path(
        "api/internal/discord/signup-delivery/sending/",
        mark_signup_delivery_sending,
    ),
    path(
        "api/internal/discord/signup-delivery/complete/",
        complete_signup_delivery,
    ),
    path(
        "api/internal/discord/signup-delivery/blocked/",
        signup_delivery_blocked,
    ),
    path(
        "api/internal/discord/message-log/<int:log_id>/finalize/",
        finalize_discord_message_log,
    ),
    path("api/internal/discord/event-log/", create_discord_event_log),
    path("api/internal/discord/tournament-log/", create_tournament_log),
    path("api/internal/discord/tournament-log/<int:pk>/", update_tournament_log),
    path("api/internal/discord/events/get-or-create/", get_or_create_discord_event),
    path("api/internal/discord/events/<int:pk>/", update_discord_event),
    path("api/internal/discord/signup-message/", create_or_update_signup_message),
    path(
        "api/internal/discord/signup-message/clear/",
        clear_event_signup_state,
    ),
    path("api/internal/discord/announcement/", create_or_update_announcement),
    path("api/internal/discord/event-dm/", create_event_dm),
    path("api/internal/discord/event-dm/<int:pk>/", update_event_dm),
    path("api/internal/discord/scheduled-events/<int:pk>/", update_scheduled_event),
    path("api/internal/events/<int:pk>/transition/", transition_event_state),
    path("api/internal/events/<int:pk>/auto-close/", auto_close_event),
    path("api/internal/discord/check-log/", check_message_log_exists),
    path("api/internal/discord/message-logs/", search_message_logs),
    path("api/internal/discord/event-state/<int:event_id>/", get_discord_event_state),
    path("api/internal/discord/sync-state/", get_sync_discord_state),
    path(
        "api/internal/repeaters/<int:repeater_id>/subscribers/",
        get_repeater_subscribers,
    ),
    path(
        "api/internal/repeaters/active/",
        get_active_repeaters,
        name="internal_active_repeaters",
    ),
    path(
        "api/internal/repeaters/<int:repeater_id>/generate/",
        generate_repeater_events,
        name="internal_generate_repeater_events",
    ),
    path("api/internal/scheduled-events/due/", get_due_scheduled_events),
    path("api/internal/events/<int:event_id>/full/", get_event_for_task),
    path(
        "api/internal/signup-records/",
        InternalSignupRecordsView.as_view(),
        name="internal_signup_records",
    ),
    path(
        "api/internal/signup-ledger/",
        InternalSignupLedgerView.as_view(),
        name="internal_signup_ledger",
    ),
    path(
        "api/internal/signup-records/purge/",
        internal_signup_records_purge,
        name="internal_signup_records_purge",
    ),
    # Tournament endpoints
    path("", include("draft.internal_urls")),
    path(
        "api/internal/tournaments/<int:tournament_id>/full/",
        get_tournament_for_task,
    ),
    path(
        "api/internal/tournaments/<int:tournament_id>/participants/",
        get_tournament_participants,
    ),
    path(
        "api/internal/games/<int:game_id>/participants/",
        get_match_participants,
    ),
    # User avatar management
    path("api/internal/users/avatar-check/", list_users_for_avatar_check),
    path("api/internal/users/<int:pk>/avatar/", update_user_avatar),
    # Batched avatar refresh (worker → backend via internal_client)
    path(
        "api/internal/users/discord-linked/",
        list_discord_linked_users,
        name="internal_list_discord_linked_users",
    ),
    path(
        "api/internal/orgs/discord-guild-ids/",
        list_discord_guild_ids,
        name="internal_list_discord_guild_ids",
    ),
    path(
        "api/internal/users/avatars/bulk-update/",
        bulk_update_user_avatars,
        name="internal_bulk_update_user_avatars",
    ),
    path(
        "api/internal/orgs/discord-name-sync-targets/",
        list_discord_name_sync_targets,
        name="internal_discord_name_sync_targets",
    ),
    path(
        "api/internal/discord/member-names/bulk-update/",
        bulk_update_member_names,
        name="internal_discord_member_names_bulk_update",
    ),
    # Discord lease sweeper (worker → backend via internal_client)
    path(
        "api/internal/discord/sweep-stale-leases/",
        sweep_stale_discord_leases,
        name="internal_sweep_stale_discord_leases",
    ),
]
