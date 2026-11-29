from django.db.models.signals import post_init, post_save, pre_delete
from django.dispatch import receiver

from discordbot.server_management import channels_service
from discordbot.server_management import records as discord_records
from tournament.models import Team, Tournament


@receiver(
    pre_delete, sender="tournament.Tournament", dispatch_uid="dsm_tournament_deleted"
)
def mark_tournament_discord_channels_due(
    sender: type[Tournament], instance: Tournament, **kwargs: object
) -> None:
    discord_records.mark_owner_channels_due("tournament", instance.pk)


@receiver(pre_delete, sender="tournament.Team", dispatch_uid="dsm_team_deleted")
def mark_team_discord_channels_due(
    sender: type[Team], instance: Team, **kwargs: object
) -> None:
    discord_records.mark_owner_channels_due("team", instance.pk)


_STATE_ATTR = "_dsm_tracked_state"


@receiver(
    post_init, sender="tournament.Tournament", dispatch_uid="dsm_tournament_track_state"
)
def track_tournament_state(
    sender: type[Tournament], instance: Tournament, **kwargs: object
) -> None:
    setattr(instance, _STATE_ATTR, instance.__dict__.get("state"))


@receiver(
    post_save, sender="tournament.Tournament", dispatch_uid="dsm_tournament_state_saved"
)
def reschedule_discord_channels_on_state_change(
    sender: type[Tournament],
    instance: Tournament,
    created: bool,
    raw: bool = False,
    update_fields: frozenset[str] | None = None,
    **kwargs: object,
) -> None:
    if update_fields is not None and "state" not in update_fields:
        return
    old = getattr(instance, _STATE_ATTR, None)
    new = instance.__dict__.get("state")
    setattr(instance, _STATE_ATTR, new)
    if raw or created or old is None or new is None or old == new:
        return
    channels_service.on_tournament_state_change(instance.pk, old, new)
