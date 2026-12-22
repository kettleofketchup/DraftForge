from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps
from django.utils import timezone

MAX_EXPIRY = datetime.max.replace(tzinfo=UTC)
CHUNK = 500
EVENT_RENDERER = "event_signup_reminder"
LIVE_STATES = ("active", "blocked")


def _shift(start: datetime, window: timedelta) -> datetime:
    try:
        return start + window
    except OverflowError:
        return MAX_EXPIRY


def backfill_live_message_expiry(
    apps: StateApps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    """Give open rows the retention window enrollment would have set.

    Past-window rows keep their state; the sweep flips them while respecting leases.
    """
    LiveDiscordMessage = apps.get_model("discordbot", "LiveDiscordMessage")
    Event = apps.get_model("events", "Event")
    grace = timedelta(hours=settings.LIVE_MESSAGE_EVENT_GRACE_HOURS)
    default_ttl = timedelta(hours=settings.LIVE_MESSAGE_DEFAULT_TTL_HOURS)
    now = timezone.now()
    live = LiveDiscordMessage.objects.filter(state__in=LIVE_STATES)

    event_rows = list(
        live.filter(renderer=EVENT_RENDERER).values_list("pk", "subject_id")
    )
    for start in range(0, len(event_rows), CHUNK):
        chunk = event_rows[start : start + CHUNK]
        windows = {
            row["pk"]: _shift(row["ends_at"] or row["scheduled_at"], grace)
            for row in Event.objects.filter(
                pk__in={subject_id for _, subject_id in chunk}
            ).values("pk", "scheduled_at", "ends_at")
        }
        LiveDiscordMessage.objects.bulk_update(
            [
                LiveDiscordMessage(pk=pk, expires_at=windows.get(subject_id, now))
                for pk, subject_id in chunk
            ],
            ["expires_at"],
        )

    other_rows = list(
        live.exclude(renderer=EVENT_RENDERER).values_list(
            "pk", "dm__sent_at", "dm__finished_at"
        )
    )
    for start in range(0, len(other_rows), CHUNK):
        LiveDiscordMessage.objects.bulk_update(
            [
                LiveDiscordMessage(
                    pk=pk, expires_at=_shift(sent_at or finished_at or now, default_ttl)
                )
                for pk, sent_at, finished_at in other_rows[start : start + CHUNK]
            ],
            ["expires_at"],
        )


class Migration(migrations.Migration):

    dependencies = [
        ("discordbot", "0027_survey_claim_binding"),
        ("events", "0054_signup_windows"),
    ]

    operations = [
        migrations.AlterField(
            model_name="livediscordmessage",
            name="state",
            field=models.CharField(
                choices=[
                    ("active", "Active"),
                    ("missing", "Missing"),
                    ("blocked", "Blocked"),
                    ("source_gone", "Source Gone"),
                    ("expired", "Expired"),
                ],
                default="active",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="livediscordmessage",
            name="expires_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddIndex(
            model_name="livediscordmessage",
            index=models.Index(
                condition=models.Q(expires_at__isnull=False),
                fields=["expires_at", "id"],
                name="discord_live_expiry_idx",
            ),
        ),
        migrations.RunPython(
            backfill_live_message_expiry, migrations.RunPython.noop
        ),
    ]
