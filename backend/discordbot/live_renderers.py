"""Backend-side renderers for named, opt-in Discord Components V2 messages."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from django.conf import settings

from events.discord.embeds import build_subscriber_dm_v2
from events.models import Event
from events.signups.capacity import with_signup_counts


def _event_signup_reminder(subject_id: int) -> dict[str, Any] | None:
    event = (
        with_signup_counts(Event.objects.select_related("organization").nocache())
        .filter(pk=subject_id)
        .first()
    )
    if event is None:
        return None
    return build_subscriber_dm_v2(event, signup_count=event.signup_count)


RENDERERS: dict[str, Callable[[int], dict[str, Any] | None]] = {
    "event_signup_reminder": _event_signup_reminder,
}


def render_live_message(renderer: str, subject_id: int) -> dict[str, Any] | None:
    """Build current components, or return None when the subject was deleted."""
    try:
        build = RENDERERS[renderer]
    except KeyError:
        raise ValueError(f"Unknown live message renderer: {renderer}") from None
    return build(subject_id)


RetentionRule = Callable[[int, datetime], datetime | None]

_MAX_EXPIRY = datetime.max.replace(tzinfo=UTC)


def live_message_event_grace() -> timedelta:
    return timedelta(hours=settings.LIVE_MESSAGE_EVENT_GRACE_HOURS)


def event_reminder_expiry(scheduled_at: datetime, ends_at: datetime | None) -> datetime:
    try:
        return (ends_at or scheduled_at) + live_message_event_grace()
    except OverflowError:
        return _MAX_EXPIRY


def _event_signup_reminder_expiry(subject_id: int, now: datetime) -> datetime:
    event = (
        Event.objects.nocache()
        .filter(pk=subject_id)
        .values("scheduled_at", "ends_at")
        .first()
    )
    if event is None:
        return now
    return event_reminder_expiry(event["scheduled_at"], event["ends_at"])


RETENTION: dict[str, RetentionRule] = {
    "event_signup_reminder": _event_signup_reminder_expiry,
}


def live_message_expiry(renderer: str, subject_id: int, *, now: datetime) -> datetime:
    """Return when a newly enrolled message stops being edited."""
    rule = RETENTION.get(renderer)
    expiry = rule(subject_id, now) if rule is not None else None
    if expiry is not None:
        return expiry
    return now + timedelta(hours=settings.LIVE_MESSAGE_DEFAULT_TTL_HOURS)
