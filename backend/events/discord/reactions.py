"""
Reaction-based signup handlers.

Called by the Discord bot gateway (discordbot/bot/client.py) when users react to event
announcement messages. These are synchronous functions — the bot calls
them from async handlers via sync_to_async or database_sync_to_async.
"""

from typing import Any

from app.models import CustomUser
from discordbot.models import DiscordEventMsgSignup, DiscordMessageLog
from discordbot.schemas import ReactionResponse
from events.constants import Commitment, SignupMeans, SignupStatus
from events.discord._shared import (
    _early_refusal,
    event_presentation,
    friend_id_notice,
    refusal_response,
)
from events.discord.friend_id import discord_friend_id_check
from events.eligibility.membership import requires_membership
from events.models import Event, EventSignup
from events.signups.ledger import SignupActor
from telemetry.logging import get_logger

logger = get_logger(__name__)


def _refused(payload: dict[str, Any]) -> ReactionResponse:
    return ReactionResponse.model_validate(
        {"success": False, "detail": "signup_refused", **payload}
    )


def handle_reaction_signup(
    discord_message_id: int | str,
    discord_user_id: int | str,
    *,
    attempt_id: str,
    member_role_ids: list[str] | None = None,
    guild_id: str | None = None,
) -> ReactionResponse:
    """Process a reaction on an event announcement -> create EventSignup.

    ``detail == "not_event_message"`` is the bot's cue for the legacy RSVP path.
    A Friend ID Steam could not find is refused with the re-entry modal
    payload; a signup admitted with an unconfirmed Friend ID carries ``notice``.
    """
    # local: cycle: events.signups.lifecycle -> events.discord -> reactions
    from events.signups.admission import SignupRefused
    from events.signups.lifecycle import process_rsvp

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
            return ReactionResponse(detail="not_event_message")

        try:
            event = Event.objects.get(pk=log_entry.source_id)
        except Event.DoesNotExist:
            return ReactionResponse(detail="event_not_found")

    if requires_membership(event):
        refusal = _early_refusal(
            event,
            discord_user_id,
            intent=Commitment.MAIN,
            means=SignupMeans.DISCORD_REACTION,
            member_role_ids=member_role_ids,
            guild_id=guild_id,
        )
        if refusal is not None:
            return _refused(refusal)

    try:
        user = CustomUser.objects.get(discordId=str(discord_user_id))
    except CustomUser.DoesNotExist:
        return ReactionResponse(detail="user_not_linked")

    check = discord_friend_id_check(None, user, event, handler="reaction_signup")
    if isinstance(check, dict):
        if check["action"] == "refused":
            return _refused(check)
        return ReactionResponse(
            detail=check.get("message") or "", action="error", event_id=event.pk
        )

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
    except SignupRefused as exc:
        return _refused(refusal_response(event, exc))
    except ValueError as e:
        logger.info(
            "reaction_signup_skipped",
            system="events",
            subsystem="discord",
            user_id=user.pk,
            event_id=event.pk,
            attempt_id=attempt_id,
            reason=str(e),
        )
        return ReactionResponse(detail=str(e), action="error", event_id=event.pk)

    logger.info(
        "reaction_signup_created",
        system="events",
        subsystem="discord",
        user_id=user.pk,
        event_id=event.pk,
        attempt_id=attempt_id,
        status=signup.status,
    )
    pending = signup.status == SignupStatus.PENDING_APPROVAL
    return ReactionResponse.model_validate(
        {
            "success": True,
            "detail": signup.status,
            "action": "signed_up",
            "event_id": event.pk,
            "event": event_presentation(event),
            "reasons": list(signup.eligibility_reasons or []) if pending else None,
            "notice": friend_id_notice(event, user),
        }
    )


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
