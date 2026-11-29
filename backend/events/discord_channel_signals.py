from datetime import datetime

from django.db.models.signals import post_init, post_save, pre_delete
from django.dispatch import receiver

from discordbot.server_management import channels_service
from discordbot.server_management import records as discord_records
from events.models import Event, EventTeam


@receiver(pre_delete, sender="events.Event", dispatch_uid="dsm_event_deleted")
def mark_event_discord_channels_due(
    sender: type[Event], instance: Event, **kwargs: object
) -> None:
    discord_records.mark_owner_channels_due("event", instance.pk)


@receiver(pre_delete, sender="events.EventTeam", dispatch_uid="dsm_event_team_deleted")
def mark_event_team_discord_channels_due(
    sender: type[EventTeam], instance: EventTeam, **kwargs: object
) -> None:
    discord_records.mark_owner_channels_due("event_team", instance.pk)


_TIMING_ATTR = "_dsm_tracked_timing"
_TIMING_FIELDS = ("ends_at", "scheduled_at")


def _timing(instance: Event) -> tuple[datetime | None, ...]:
    return tuple(instance.__dict__.get(f) for f in _TIMING_FIELDS)


@receiver(post_init, sender="events.Event", dispatch_uid="dsm_event_track_timing")
def track_event_timing(sender: type[Event], instance: Event, **kwargs: object) -> None:
    setattr(instance, _TIMING_ATTR, _timing(instance))


@receiver(post_save, sender="events.Event", dispatch_uid="dsm_event_timing_saved")
def reschedule_discord_channels_on_timing_change(
    sender: type[Event],
    instance: Event,
    created: bool,
    raw: bool = False,
    update_fields: frozenset[str] | None = None,
    **kwargs: object,
) -> None:
    if update_fields is not None and not set(_TIMING_FIELDS) & set(update_fields):
        return
    old = getattr(instance, _TIMING_ATTR, None)
    new = _timing(instance)
    setattr(instance, _TIMING_ATTR, new)
    if raw or created or old is None or old == new:
        return
    channels_service.on_event_timing_change(instance.pk, closed=False)
