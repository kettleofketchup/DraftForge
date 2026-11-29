from django.db.models.signals import pre_delete
from django.dispatch import receiver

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
