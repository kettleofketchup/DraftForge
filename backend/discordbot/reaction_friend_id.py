"""DM a member the Friend ID outcome of a reaction signup."""

from __future__ import annotations

from typing import Literal
from uuid import uuid4

import discord

from discordbot.components.base import (
    FriendIdReentryView,
    friend_id_reentry_view,
    offers_friend_id_reentry,
)
from discordbot.dm_keys import friend_id_check_key
from discordbot.gateway_dm import send_user_dm
from discordbot.models import DMKind, DMSubject
from discordbot.schemas import ReactionResponse
from discordbot.signup_responses import refusal_reply
from telemetry.logging import get_logger

log = get_logger(__name__)

_DELIVERED = frozenset({"sent", "duplicate"})


async def dm_reaction_friend_id_result(
    member: discord.abc.User | None, result: ReactionResponse
) -> bool:
    """DM the re-entry prompt on not found, or the unconfirmed notice on success.

    Returns True when it owned a not-found refusal, so the caller skips the
    generic refusal DM. Never posts in the channel: a member with closed DMs
    only gets a log line.
    """
    outcome: Literal["not_found", "unconfirmed"]
    payload = result.model_dump(mode="json")
    embed: discord.Embed | None = None
    view: FriendIdReentryView | None = None
    content: str | None = None
    event_id = result.event_id
    if result.success:
        if not result.notice:
            return False
        outcome = "unconfirmed"
        content = f"⚠️ {result.notice}"
    elif offers_friend_id_reentry(payload):
        outcome = "not_found"
    else:
        return False

    fields = {
        "system": "discord",
        "subsystem": "dm",
        "result": outcome,
        "event_id": event_id,
    }
    if member is None or event_id is None:
        log.warning(
            "reaction_friend_id_dm_skipped",
            **fields,
            reason="no_member" if member is None else "no_event",
        )
        return False
    if outcome == "not_found":
        reply = refusal_reply(
            {
                "action": result.action,
                "event_id": event_id,
                "event": payload["event"],
                "reasons": payload["reasons"],
                "message": result.message,
            },
            event_id=event_id,
        )
        content, embed = reply.content, reply.embed
        view = friend_id_reentry_view(payload, event_id, reply.view)

    sent = await send_user_dm(
        member,
        kind=DMKind.FRIEND_ID_CHECK,
        idempotency_key=friend_id_check_key(
            event_id=event_id, discord_id=str(member.id), request_id=uuid4().hex
        ),
        subject=(DMSubject.EVENT, event_id),
        context={"result": outcome},
        content=content,
        embed=embed,
        view=view,
    )
    if view is not None:
        view.message = sent.message
    if sent.outcome in _DELIVERED:
        log.info(
            "reaction_friend_id_dm_sent",
            **fields,
            discord_user_id=str(member.id),
            dm_outcome=sent.outcome,
        )
        return outcome == "not_found"
    log.warning(
        "reaction_friend_id_dm_failed",
        **fields,
        discord_user_id=str(member.id),
        dm_outcome=sent.outcome,
    )
    if view is not None:
        view.stop()
    return outcome == "not_found"
