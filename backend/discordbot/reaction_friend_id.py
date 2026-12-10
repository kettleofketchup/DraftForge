"""DM a member the Friend ID outcome of a reaction signup."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal
from uuid import uuid4

import discord

from discordbot.components.base import FriendIdReentryView
from discordbot.dm_keys import friend_id_check_key
from discordbot.gateway_dm import send_user_dm
from discordbot.models import DMKind, DMSubject
from telemetry.logging import get_logger

log = get_logger(__name__)

NOT_FOUND_DETAIL = "steam_account_not_found"
_DELIVERED = frozenset({"sent", "duplicate"})


async def dm_reaction_friend_id_result(
    member: discord.abc.User | None, result: Mapping[str, Any]
) -> None:
    """DM the re-entry prompt on not found, or the unconfirmed notice on success.

    Never posts in the channel: a member with closed DMs only gets a log line.
    """
    outcome: Literal["not_found", "unconfirmed"]
    view: FriendIdReentryView | None = None
    event_id = result.get("event_id")
    if result.get("success"):
        if not result.get("notice"):
            return
        outcome = "unconfirmed"
        content = f"⚠️ {result['notice']}"
    elif result.get("detail") == NOT_FOUND_DETAIL:
        outcome = "not_found"
        content = f"❌ {result.get('message') or ''}"
    else:
        return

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
        return
    if outcome == "not_found":
        view = FriendIdReentryView(
            event_id,
            result.get("game_type"),
            result.get("prefill") or {"friend_id": ""},
            result.get("modal_config") or {},
        )

    sent = await send_user_dm(
        member,
        kind=DMKind.FRIEND_ID_CHECK,
        idempotency_key=friend_id_check_key(
            event_id=event_id, discord_id=str(member.id), request_id=uuid4().hex
        ),
        subject=(DMSubject.EVENT, event_id),
        context={"result": outcome},
        content=content,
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
        return
    log.warning(
        "reaction_friend_id_dm_failed",
        **fields,
        discord_user_id=str(member.id),
        dm_outcome=sent.outcome,
    )
    if view is not None:
        view.stop()
