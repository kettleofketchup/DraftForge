"""
Reaction-based signup handlers.

Called by the Discord bot gateway (bot.py) when users react to event
announcement messages. These are synchronous functions — the bot calls
them from async handlers via sync_to_async or database_sync_to_async.
"""

from app.models import CustomUser
from discordbot.models import DiscordEventMsgSignup, DiscordMessageLog
from events.constants import Commitment, SignupMeans
from events.discord._shared import _early_refusal
from events.models import Event, EventSignup
from events.signups.ledger import SignupActor
from telemetry.logging import get_logger

logger = get_logger(__name__)


def handle_reaction_signup(
    discord_message_id: int | str, discord_user_id: int | str
) -> tuple[bool, str]:
    """Process a reaction on an event announcement -> create EventSignup.

    Returns (success: bool, detail: str) tuple.
    """
    # local: cycle: events.signups.lifecycle -> events.discord -> reactions
    from events.signups.lifecycle import process_rsvp

    # 1. Find the event from the announcement message
    # Try new model first
    signup_msg = (
        DiscordEventMsgSignup.objects.filter(
            message_id=str(discord_message_id),
            has_posted=True,
        )
        .select_related("event")
        .first()
    )

    if signup_msg:
        event = signup_msg.event
    else:
        # Fall back to DiscordMessageLog for pre-migration messages
        log_entry = DiscordMessageLog.objects.filter(
            discord_message_id=str(discord_message_id),
            source="event_announcement",
            success=True,
        ).first()
        if not log_entry:
            return False, "not_event_message"

        try:
            event = Event.objects.get(pk=log_entry.source_id)
        except Event.DoesNotExist:
            return False, "event_not_found"

    # 2. Find the user by Discord ID
    try:
        user = CustomUser.objects.get(discordId=str(discord_user_id))
    except CustomUser.DoesNotExist:
        return False, "user_not_linked"

    refusal = _early_refusal(
        event,
        discord_user_id,
        intent=Commitment.MAIN,
        means=SignupMeans.DISCORD_REACTION,
    )
    if refusal is not None:
        return False, refusal["message"]

    # 3. Process the RSVP
    try:
        signup = process_rsvp(
            event,
            user,
            actor=SignupActor.discord(
                user,
                means=SignupMeans.DISCORD_REACTION,
                correlation_id=f"reaction:{discord_message_id}:{discord_user_id}",
            ),
        )
        logger.info(
            "reaction_signup_created",
            system="events",
            subsystem="discord",
            user_id=user.pk,
            event_id=event.pk,
            status=signup.status,
        )
        return True, signup.status
    except ValueError as e:
        logger.info(
            "reaction_signup_skipped",
            system="events",
            subsystem="discord",
            user_id=user.pk,
            event_id=event.pk,
            reason=str(e),
        )
        return False, str(e)


def handle_reaction_cancel(
    discord_message_id: int | str, discord_user_id: int | str
) -> tuple[bool, str]:
    """Process a reaction removal on an event announcement -> cancel EventSignup.

    Returns (success: bool, detail: str) tuple.
    """
    # local: cycle: events.signups.lifecycle -> events.discord -> reactions
    from events.signups.lifecycle import cancel_signup

    # Try new model first
    signup_msg = (
        DiscordEventMsgSignup.objects.filter(
            message_id=str(discord_message_id),
            has_posted=True,
        )
        .select_related("event")
        .first()
    )

    if signup_msg:
        event = signup_msg.event
    else:
        # Fall back to DiscordMessageLog for pre-migration messages
        log_entry = DiscordMessageLog.objects.filter(
            discord_message_id=str(discord_message_id),
            source="event_announcement",
            success=True,
        ).first()
        if not log_entry:
            return False, "not_event_message"

        try:
            event = Event.objects.get(pk=log_entry.source_id)
        except Event.DoesNotExist:
            return False, "event_not_found"

    try:
        user = CustomUser.objects.get(discordId=str(discord_user_id))
    except CustomUser.DoesNotExist:
        return False, "user_not_linked"

    try:
        signup = EventSignup.objects.get(event=event, user=user)
        cancel_signup(
            signup,
            actor=SignupActor.discord(
                user,
                means=SignupMeans.DISCORD_REACTION,
                correlation_id=f"reaction:{discord_message_id}:{discord_user_id}",
            ),
        )
        logger.info(
            "reaction_signup_cancelled",
            system="events",
            subsystem="discord",
            user_id=user.pk,
            event_id=event.pk,
        )
        return True, "cancelled"
    except EventSignup.DoesNotExist:
        return False, "no_signup"
    except ValueError as e:
        return False, str(e)
