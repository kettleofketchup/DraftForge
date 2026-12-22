"""Bot-facing internal HTTP API.

These routes are mounted under ``api/internal/discord/`` from
``backend/urls/__init__.py`` and authenticated via ``X-Internal-Token``. The Discord
bot process posts to them through ``discordbot.internal_client.signup_actions``
so the backend stays the sole DB writer (the bot's overlay-fs cannot see
ORM writes made in the Daphne container).

The internal view modules handle signup, voice, DM ledger, leadership review,
and live message operations.
"""

from django.urls import URLPattern, URLResolver, include, path

from . import internal_dm_views as _dm_views
from . import internal_leadership_views as _leadership_views
from . import internal_live_views as _live_views
from . import internal_membership_views as _membership_views
from . import internal_signup_views as _signup_views
from . import internal_voice_views as _voice_views
from .activity_launch import activity_launch, activity_notification_invite

urlpatterns: list[URLPattern | URLResolver] = [
    path(
        "server-management/",
        include("discordbot.server_management.internal_urls_channels"),
    ),
    path("server-management/", include("discordbot.server_management.internal_urls")),
    path(
        "membership-sync/targets/",
        _membership_views.targets,
        name="internal_membership_targets",
    ),
    *[
        path(
            f"membership-sync/{operation}/",
            _membership_views.membership_endpoint,
            {"operation": operation},
            name="internal_membership_" + operation.replace("/", "_").replace("-", "_"),
        )
        for operation in (
            "sources/claim",
            "sources/heartbeat",
            "hints",
            "runs/claim-due",
            "checks/claim",
            "checks/results",
            "sweep",
        )
    ],
    *[
        path(
            f"membership-sync/runs/<uuid:run_id>/{operation}/",
            _membership_views.membership_endpoint,
            {"operation": operation},
            name="internal_membership_run_" + operation,
        )
        for operation in (
            "pages",
            "finalize",
            "advance",
            "renew",
            "release",
            "finish",
            "fail",
        )
    ],
    path("live-messages/claim/", _live_views.claim, name="internal_live_edit_claim"),
    path("live-messages/expire/", _live_views.expire, name="internal_live_edit_expire"),
    path(
        "live-messages/<int:pk>/finish/",
        _live_views.finish,
        name="internal_live_edit_finish",
    ),
    path("activity-launch/", activity_launch, name="internal_activity_launch"),
    path(
        "activity-notification-invite/",
        activity_notification_invite,
        name="internal_activity_notification_invite",
    ),
    path(
        "signup-button/",
        _signup_views.signup_button,
        name="internal_discord_signup_button",
    ),
    path(
        "signup-modal-submit/",
        _signup_views.signup_modal_submit,
        name="internal_discord_signup_modal_submit",
    ),
    path(
        "rank-status-select/",
        _signup_views.rank_status_select,
        name="internal_discord_rank_status_select",
    ),
    path(
        "rank-medal-select/",
        _signup_views.rank_medal_select,
        name="internal_discord_rank_medal_select",
    ),
    path(
        "battle-cup-submit/",
        _signup_views.battle_cup_submit,
        name="internal_discord_battle_cup_submit",
    ),
    path(
        "screenshot-upload/",
        _signup_views.screenshot_upload,
        name="internal_discord_screenshot_upload",
    ),
    path(
        "notify-button/",
        _signup_views.notify_button,
        name="internal_discord_notify_button",
    ),
    path(
        "decline-button/",
        _signup_views.decline_button,
        name="internal_discord_decline_button",
    ),
    path(
        "tentative-button/",
        _signup_views.tentative_button,
        name="internal_discord_tentative_button",
    ),
    path(
        "on-behalf-signup/",
        _signup_views.on_behalf_signup,
        name="internal_discord_on_behalf_signup",
    ),
    path(
        "save-positions/",
        _signup_views.save_positions,
        name="internal_discord_save_positions",
    ),
    path(
        "set-position/",
        _signup_views.set_position,
        name="internal_discord_set_position",
    ),
    path(
        "rank-flow-state/",
        _signup_views.rank_flow_state,
        name="internal_discord_rank_flow_state",
    ),
    path(
        "check-site-admin/",
        _signup_views.check_site_admin_view,
        name="internal_discord_check_site_admin",
    ),
    path(
        "reaction-signup/",
        _signup_views.reaction_signup_view,
        name="internal_discord_reaction_signup",
    ),
    path(
        "reaction-cancel/",
        _signup_views.reaction_cancel_view,
        name="internal_discord_reaction_cancel",
    ),
    path(
        "legacy-rsvp/set/",
        _signup_views.legacy_rsvp_set_view,
        name="internal_discord_legacy_rsvp_set",
    ),
    path(
        "legacy-rsvp/remove/",
        _signup_views.legacy_rsvp_remove_view,
        name="internal_discord_legacy_rsvp_remove",
    ),
    path(
        "legacy-event/create/",
        _signup_views.legacy_event_create_view,
        name="internal_discord_legacy_event_create",
    ),
    path(
        "voice/watched-channels/",
        _voice_views.voice_watched_channels,
        name="internal_discord_voice_watched_channels",
    ),
    path(
        "voice/state/",
        _voice_views.voice_state,
        name="internal_discord_voice_state",
    ),
    path(
        "voice/snapshot/",
        _voice_views.voice_snapshot,
        name="internal_discord_voice_snapshot",
    ),
    path("dms/claim/", _dm_views.dm_claim, name="internal_dm_claim"),
    path(
        "dms/<int:dm_id>/sending/",
        _dm_views.dm_sending,
        name="internal_dm_sending",
    ),
    path(
        "dms/<int:dm_id>/finalize/",
        _dm_views.dm_finalize,
        name="internal_dm_finalize",
    ),
    path("dms/click/", _dm_views.dm_click, name="internal_dm_click"),
    path(
        "leadership/review-click/",
        _leadership_views.review_click,
        name="internal_leadership_review_click",
    ),
]
