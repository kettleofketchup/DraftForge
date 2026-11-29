from django.db.models.signals import pre_delete
from django.dispatch import receiver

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
