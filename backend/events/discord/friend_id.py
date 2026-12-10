"""The Friend ID check shared by the Discord signup entry points."""

from __future__ import annotations

from typing import Any, Final

from django.core.exceptions import ValidationError

from app.models import CustomUser
from events.constants import Commitment
from events.discord.providers.registry import get_signup_handler
from events.eligibility import (
    FriendIdCheck,
    check_signup_friend_id,
    friend_id_check_needed,
)
from events.models import Event
from events.signups.admission import friend_id_check_applies
from org.models import OrgUser
from telemetry.logging import get_logger

log = get_logger(__name__)

NOT_FOUND_CODE: Final = "steam_account_not_found"
DISCORD_NOT_FOUND_MESSAGE: Final = (
    "Steam has no account with Friend ID {id}. Press **Re-enter Friend ID** and "
    "type the number from your Dota 2 profile or Steam friends page. Entering the "
    "same number checks it with Steam again."
)
TENTATIVE_NOT_FOUND_MESSAGE: Final = (
    "Steam has no account with Friend ID {id}. Update your Friend ID on your "
    "DraftForge profile, then press **Tentative** again."
)
NEEDS_DETAILS_MESSAGE: Final = (
    "Your signup needs a few more details. Press the button to continue."
)


def not_found_message(
    exc: ValidationError, intent: Commitment = Commitment.MAIN
) -> str:
    template = (
        TENTATIVE_NOT_FOUND_MESSAGE
        if intent == Commitment.MAYBE
        else DISCORD_NOT_FOUND_MESSAGE
    )
    return template.format(id=exc.params["account_id"])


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


def friend_id_not_found(
    event: Event,
    message: str,
    *,
    prefill: dict[str, Any] | None = None,
    user: CustomUser | None = None,
) -> dict[str, Any]:
    """The ``friend_id_not_found`` reply: reopen the signup modal with an empty field."""
    config = get_signup_handler(event.game_type).modal_config(event)
    if prefill is None:
        config.require_steam_id = True
        prefill = _reentry_prefill(event, user)
    return {
        "action": "friend_id_not_found",
        "message": message,
        "game_type": event.game_type,
        "prefill": prefill,
        "modal_config": config.model_dump(),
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
    """Run the signup Friend ID check; a dict is the reply that refuses it.

    ``gated`` skips the check when the signup would be refused for another
    reason, so no lookup is spent on it. Call outside atomic.
    """
    if not friend_id_check_needed(fid, user, event):
        return FriendIdCheck.SKIPPED
    if gated and not friend_id_check_applies(event, user, intent):
        return FriendIdCheck.SKIPPED
    try:
        return check_signup_friend_id(fid, user, event, network=network)
    except ValidationError as exc:
        log.info(
            "signup_input_rejected",
            system="discord",
            subsystem="interaction",
            handler=handler,
            reason=exc.code,
        )
        if exc.code == NOT_FOUND_CODE:
            return friend_id_not_found(event, not_found_message(exc, intent), user=user)
        return {"action": "error", "message": exc.messages[0]}
