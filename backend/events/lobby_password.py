"""Event lobby passwords: series -> event -> tournament cascade."""

# One password per event, used by every lobby of every tournament of the
# event (lobby.passwords). A series holds the mode and, in fixed mode, the
# password; each event stores its effective password and copies it onto its
# tournament. A lobby keeps the password it was created with, so a change
# only affects lobbies created afterwards.

from django.db import transaction

from common.cache_utils import invalidate_after_commit
from events.models import Event, EventRepeater
from lobby.passwords import PasswordMode, generate_password
from telemetry.logging import get_logger
from tournament.models import Tournament

logger = get_logger(__name__)


def series_lobby_password(
    repeater: EventRepeater, previous_mode: str, previous_password: str
) -> str:
    """The password an on-schedule event gets from its series.

    Fixed: the series' password. Random: the event keeps its own generated
    password, and gets a new one when it had a fixed one (or none).
    """
    if repeater.dota_lobby_password_mode == PasswordMode.FIXED:
        return repeater.dota_lobby_password
    if previous_mode == PasswordMode.RANDOM and previous_password:
        return previous_password
    return generate_password()


def push_lobby_password_to_tournament(event: Event) -> bool:
    """Copy only the event's password to its tournament unless it is past.

    sync_tournament_from_event copies everything to a future tournament; this
    also reaches an in-progress one, whose next lobbies must use the new
    password. Returns whether the tournament changed.
    """
    tournament = event.tournament
    if tournament is None:
        return False
    # Decided by the database, not a possibly cached tournament.
    changed = (
        Tournament.objects.filter(pk=tournament.pk)
        .exclude(state="past")
        .exclude(dota_lobby_password=event.dota_lobby_password)
        .update(dota_lobby_password=event.dota_lobby_password)
    )
    if not changed:
        return False
    tournament.dota_lobby_password = event.dota_lobby_password
    invalidate_after_commit(tournament)
    return True


def log_lobby_password_changed(event: Event, reason: str) -> None:
    """Log that an event's lobby password changed. Never logs the value."""
    logger.info(
        "lobby_password_changed",
        system="events",
        subsystem="services",
        event_id=event.pk,
        mode=event.dota_lobby_password_mode,
        reason=reason,
    )


@transaction.atomic
def regenerate_event_lobby_password(event: Event) -> Event:
    """Give a random-mode event a new password (and its tournament)."""
    if event.dota_lobby_password_mode != PasswordMode.RANDOM:
        raise ValueError("Only a random lobby password can be regenerated.")
    event.dota_lobby_password = generate_password()
    event.save(update_fields=["dota_lobby_password", "updated_at"])
    push_lobby_password_to_tournament(event)
    invalidate_after_commit(event)
    log_lobby_password_changed(event, "regenerated")
    return event
