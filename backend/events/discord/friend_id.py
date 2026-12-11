"""The Friend ID check shared by the Discord signup entry points."""

from __future__ import annotations

from typing import Any, Final

from django.core.exceptions import ValidationError

from app.models import CustomUser
from events.constants import Commitment
from events.discord._shared import refusal_response
from events.discord.providers.registry import get_signup_handler
from events.eligibility import FriendIdCheck
from events.eligibility_contract.reasons import ReasonCode
from events.models import Event
from events.signups.ledger import SignupActor
from org.models import OrgUser
from telemetry.logging import get_logger

log = get_logger(__name__)

DISCORD_NOT_FOUND_MESSAGE: Final = (
    'Steam has no account with Friend ID {id}. Press "Re-enter Friend ID" and '
    "type the number from your Dota 2 profile or Steam friends page. Entering the "
    "same number checks it with Steam again."
)
TENTATIVE_NOT_FOUND_MESSAGE: Final = (
    "Steam has no account with Friend ID {id}. Update your Friend ID on your "
    "DraftForge profile, then press Tentative again."
)
NEEDS_DETAILS_MESSAGE: Final = (
    "Your signup needs a few more details. Press the button to continue."
)


def _reentry_prefill(event: Event, user: CustomUser | None) -> dict[str, Any]:
    org_user = (
        None
        if user is None
        else OrgUser.objects.filter(
            user=user, organization_id=event.organization_id
        ).first()
    )
    if org_user is None:
        return {"friend_id": ""}
    org_user.user = user
    return {**get_signup_handler(event.game_type).prefill(org_user), "friend_id": ""}


def reentry_payload(
    event: Event,
    *,
    prefill: dict[str, Any] | None = None,
    user: CustomUser | None = None,
) -> dict[str, Any]:
    """The signup modal to reopen with an empty Friend ID field."""
    config = get_signup_handler(event.game_type).modal_config(event)
    if prefill is None:
        config.require_steam_id = True
        prefill = _reentry_prefill(event, user)
    return {
        "game_type": event.game_type,
        "prefill": prefill,
        "modal_config": config.model_dump(),
    }


def needs_modal_followup(event: Event, prefill: dict[str, Any]) -> dict[str, Any]:
    """A deferred Sign Up that turned out to need the modal: offer a button for it."""
    return {
        "action": "needs_modal_followup",
        "message": NEEDS_DETAILS_MESSAGE,
        **reentry_payload(event, prefill=prefill),
    }


def discord_friend_id_check(
    fid: str | None,
    user: CustomUser,
    event: Event,
    *,
    handler: str,
    intent: Commitment = Commitment.MAIN,
    network: bool = True,
    gated: bool = True,
) -> FriendIdCheck | dict[str, Any]:
    """Run the signup Friend ID step; a dict is the reply that refuses it.

    A Friend ID Steam could not find is a ``refused`` reply; a main signup's
    refusal also carries the modal payload behind the bot's re-entry button.
    Call outside atomic.
    """
    # local: cycle: events.signups.admission -> creation -> events.discord
    from events.signups.admission import SignupRefused, check_friend_id

    try:
        return check_friend_id(
            event,
            user,
            fid,
            intent=intent,
            actor=SignupActor.discord(user),
            network=network,
            gated=gated,
            not_found_message=(
                TENTATIVE_NOT_FOUND_MESSAGE
                if intent == Commitment.MAYBE
                else DISCORD_NOT_FOUND_MESSAGE
            ),
        )
    except SignupRefused as exc:
        log.info(
            "signup_input_rejected",
            system="discord",
            subsystem="interaction",
            handler=handler,
            reason=ReasonCode.STEAM_ACCOUNT_NOT_FOUND,
        )
        refused = refusal_response(event, exc)
        if intent == Commitment.MAIN:
            refused.update(reentry_payload(event, user=user))
        return refused
    except ValidationError as exc:
        log.info(
            "signup_input_rejected",
            system="discord",
            subsystem="interaction",
            handler=handler,
            reason=exc.code,
        )
        return {"action": "error", "message": exc.messages[0]}
