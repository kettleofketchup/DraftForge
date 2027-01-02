"""Lightweight Celery app that doesn't load the full Django stack.

Uses config.settings_celery instead of backend.settings.
"""

import os

from celery import Celery, Task
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_celery")

import django

django.setup()

# Initialize telemetry (structlog + optional OTel tracing).
# Solo pool has no fork, so init once in the main process.
from telemetry.config import init_telemetry  # noqa: E402 - needs django.setup()

init_telemetry()

app = Celery("dtx")
app.config_from_object("django.conf:settings", namespace="CELERY")

app.autodiscover_tasks()
app.autodiscover_tasks(["events"], related_name="tournament_tasks")
app.autodiscover_tasks(["org.leadership"], related_name="tasks")
app.autodiscover_tasks(["discordbot.membership"], related_name="tasks")
app.autodiscover_tasks(["config"], related_name="tasks_org_api_sync")

# Beat schedule — copied from config/celery.py
_beat_schedule = {
    "dispatch-discord-membership-sync": {
        "task": "discordbot.membership_tasks.dispatch_membership_sync",
        "schedule": 60.0,
        "options": {"expires": 60},
    },
    "dispatch-due-survey-exports": {
        "task": "surveys.tasks.dispatch_due_exports",
        "schedule": 60.0,
    },
    "dispatch-due-surveys": {
        "task": "surveys.tasks.dispatch_due_surveys",
        "schedule": 60.0,
    },
    "sweep-season-notices": {
        "task": "seasons.tasks.sweep_season_notices",
        "schedule": 60.0,
        "options": {"expires": 55},
    },
    "sync-league-matches-every-minute": {
        "task": "steam.tasks.sync_all_steam_leagues_task",
        "schedule": 60.0,
    },
    "check-discord-scheduled-events": {
        "task": "discordbot.tasks.check_scheduled_events",
        "schedule": 60.0,
    },
    # dota_lobby lobbies: catch up on missed webhooks, resend unanswered
    # creates, create lobbies for eligible games. No-op unless
    # DOTA_LOBBY_ENABLED. Keep in step with the other beat schedule file.
    "reconcile-dota-lobbies": {
        "task": "lobby.tasks.reconcile_dota_lobbies",
        "schedule": 60.0,
    },
    "sweep-auto-herodrafts": {
        "task": "events.tournament_tasks.sweep_auto_herodrafts",
        "schedule": 10.0,
    },
    "refresh-live-discord-messages": {
        "task": "discordbot.tasks.refresh_live_messages",
        "schedule": 15.0,
        "options": {"expires": 15},
    },
    "expire-live-discord-messages": {
        "task": "discordbot.tasks.expire_live_messages",
        "schedule": 300.0,
        "options": {"expires": 300},
    },
    "sweep-stale-discord-leases": {
        "task": "discordbot.tasks.sweep_stale_discord_leases",
        "schedule": 60.0,
    },
    "refresh-discord-avatars": {
        "task": "user.tasks.avatar_refresh.refresh_discord_avatars",
        "schedule": 300.0,
        "kwargs": {"batch_size": 50},
    },
    "refresh-all-discord-data-daily": {
        "task": "user.tasks.avatar_refresh.refresh_all_discord_data",
        "schedule": crontab(hour=4, minute=0),
    },
    # Daily batched avatar refresh — see celery.py. Fetches guild members
    # in the worker (process-local LocMem cache) and bulk-updates User.avatar.
    "refresh-avatars-batched-daily": {
        "task": "user.tasks.avatar_refresh.refresh_avatars_batched",
        "schedule": crontab(hour=4, minute=15),
    },
    "purge-mmr-screenshots-nightly": {
        "task": "org.tasks.purge_expired_mmr_screenshots",
        "schedule": crontab(hour=3, minute=30),
    },
    "purge-signup-records-nightly": {
        "task": "events.tasks.purge_expired_signup_records",
        "schedule": crontab(hour=4, minute=30),
    },
    "purge-ops-notices-nightly": {
        "task": "opsnotices.tasks.purge_expired_ops_notices",
        "schedule": crontab(hour=4, minute=45),
    },
    "sync-active-org-discord-names": {
        "task": "user.tasks.discord_name_sync.sync_active_org_discord_names",
        "schedule": 1800.0,
    },
    "sync-all-discord-management": {
        "task": "discordbot.server_management.tasks.sync_all_discord_management",
        "schedule": 1800.0,
    },
    "cleanup-due-team-channels": {
        "task": "discordbot.server_management.channel_tasks.cleanup_due_team_channels",
        "schedule": 3600.0,
    },
    # Org API connection syncs: claim due pulls, tests and deliveries, and
    # purge run history past its 90-day retention. Keep both files in step.
    "org-api-sync-sweep": {
        "task": "config.tasks_org_api_sync.org_api_sync_sweep",
        "schedule": 60.0,
    },
    "org-api-sync-cleanup-daily": {
        "task": "config.tasks_org_api_sync.org_api_sync_cleanup",
        "schedule": crontab(hour=3, minute=30),
    },
}

_event_tasks = {
    "generate-upcoming-events-hourly": {
        "task": "events.tasks.generate_upcoming_events",
        "schedule": 3600.0,
    },
    "open-scheduled-signups-every-minute": {
        "task": "events.tasks.open_scheduled_signups",
        "schedule": 60.0,
    },
    "check-event-reminders": {
        "task": "events.tasks.check_event_reminders",
        "schedule": 30.0,
    },
    "sync-discord-events": {
        "task": "events.tasks.sync_discord_events",
        "schedule": 60.0,
    },
    "cleanup-stale-events-hourly": {
        "task": "events.tasks.cleanup_stale_events",
        "schedule": 3600.0,
    },
}

_beat_schedule.update(_event_tasks)

app.conf.beat_schedule = _beat_schedule


@app.task(bind=True, ignore_result=True)
def debug_task(self: Task) -> None:
    print(f"Request: {self.request!r}")
