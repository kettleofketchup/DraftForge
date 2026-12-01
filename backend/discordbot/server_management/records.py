from typing import Literal

from django.utils import timezone

from discordbot.models_server_management import LIVE_STATES, DiscordManagedChannel
from telemetry.logging import get_logger

log = get_logger(__name__)

OwnerField = Literal["tournament", "team", "event", "event_team"]


def mark_owner_channels_due(field: OwnerField, pk: int) -> int:
    count = DiscordManagedChannel.objects.filter(
        **{
            f"{field}_id": pk,
            "state__in": (*LIVE_STATES, DiscordManagedChannel.State.PENDING_DELETE),
        }
    ).update(
        state=DiscordManagedChannel.State.PENDING_DELETE,
        delete_after=timezone.now(),
        last_error={"delete_intent": "owner"},
    )
    if count:
        log.info(
            "dsm_owner_channels_due",
            system="discord",
            subsystem="server_management",
            owner=field,
            owner_id=pk,
            count=count,
        )
    return count
