"""DM-with-ephemeral-fallback helper for signup-flow Discord interactions.

Issues #191, #192: signup messages should land as DMs (persistent, notification-
generating) rather than ephemerals that auto-dismiss after 60 seconds. The DM
goes through the ledger (``discordbot.gateway_dm``). When it is not delivered
(DMs disabled, ledger unreachable, Discord error), fall back to ephemeral and
prefix with <@user_id> so they get a notification badge.

CRITICAL — `thinking=True` on defer for component interactions:

    For a *component* (button) interaction, discord.py's `defer(ephemeral=...)`
    without `thinking=True` issues a `DEFERRED_MESSAGE_UPDATE` (type 6). That
    type does NOT create a new response message — it silently defers an
    *update to the source message* (the message the button lives on), and
    the `ephemeral` flag is ignored. After that, `@original` IS the source
    message, so `delete_original_response()` deletes the public signup post.

    Passing `thinking=True` switches discord.py to
    `DEFERRED_CHANNEL_MESSAGE_WITH_SOURCE` (type 5), creating a fresh
    ephemeral placeholder. Then `@original` is that placeholder and
    `delete_original_response()` cleans up only the placeholder.

    Removing `thinking=True` here will start deleting users' signup posts
    on every button click again. Do not change without re-reading this.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any, Literal

import discord
from asgiref.sync import sync_to_async
from discord.utils import MISSING
from django.conf import settings

from discordbot.dm import DMOutcome, DMRequest, send_dm
from discordbot.dm_keys import reaction_signup_confirmation_key, signup_confirmation_key
from discordbot.gateway_dm import send_interaction_dm
from discordbot.models import DMKind, DMSubject
from discordbot.refusals import build_fix_view, build_pending_embed, build_refusal_embed
from discordbot.schemas import ReactionResponse
from events.constants import SignupStatus
from events.eligibility_contract.schemas import EventPresentation
from events.schemas import SignupActionResponse, signed_up_text
from telemetry.logging import get_logger

log = get_logger(__name__)


def notice_line(notice: str) -> str:
    return f"⚠️ {notice}"


def with_notice(text: str, notice: str | None) -> str:
    """Append the unconfirmed Friend ID notice to a success reply."""
    return f"{text}\n{notice_line(notice)}" if notice else text


SignupResult = Literal[
    "signed_up", "tentative", "declined", "screenshot_saved", "refused"
]


@dataclass(frozen=True)
class SignupReply:
    content: str | None
    embed: discord.Embed | None = None
    view: discord.ui.View | None = None


def _payload(result: Mapping[str, Any] | SignupActionResponse) -> SignupActionResponse:
    if isinstance(result, SignupActionResponse):
        return result
    return SignupActionResponse.model_validate(dict(result))


def _presentation(payload: SignupActionResponse, event_id: int) -> EventPresentation:
    if payload.event is not None:
        return payload.event
    return EventPresentation(
        event_id=event_id,
        title="this event",
        url=f"{settings.SITE_URL.rstrip('/')}/events/{event_id}",
    )


def signed_up_reply(
    result: Mapping[str, Any] | SignupActionResponse,
    *,
    event_id: int,
    text: str | None = None,
    prefix: str = "",
) -> SignupReply:
    """Success text, plus the reasons a pending RSVP is waiting on staff for."""
    payload = _payload(result)
    status = payload.status or ""
    pending = status == SignupStatus.PENDING_APPROVAL and bool(payload.reasons)
    labels = None if pending else payload.unmet_labels
    content = with_notice(
        f"✅ {text or prefix + signed_up_text(status, labels)}", payload.notice
    )
    if not pending:
        return SignupReply(content)
    event = _presentation(payload, event_id)
    reasons = payload.reasons or []
    return SignupReply(
        content,
        build_pending_embed(reasons, event),
        build_fix_view(reasons, event),
    )


def refusal_reply(
    result: Mapping[str, Any] | SignupActionResponse, *, event_id: int
) -> SignupReply:
    """Why a signup was refused and the links that fix it."""
    payload = _payload(result)
    if not payload.reasons:
        return SignupReply(f"❌ {payload.message or 'We could not sign you up.'}")
    event = _presentation(payload, payload.event_id or event_id)
    return SignupReply(
        None,
        build_refusal_embed(payload.reasons, event),
        build_fix_view(payload.reasons, event),
    )


def reaction_reply(result: ReactionResponse) -> tuple[SignupResult, SignupReply] | None:
    """Private feedback for a refused or pending reaction RSVP, else nothing."""
    if result.event_id is None or not result.reasons:
        return None
    payload = SignupActionResponse(
        action=result.action,
        event_id=result.event_id,
        event=result.event,
        reasons=result.reasons,
        message=result.detail,
        status=result.detail if result.success else None,
    )
    if result.action == "refused":
        return "refused", refusal_reply(payload, event_id=result.event_id)
    if payload.status == SignupStatus.PENDING_APPROVAL:
        return "signed_up", signed_up_reply(payload, event_id=result.event_id)
    return None


class ResponseChannel(Enum):
    DM = "dm"
    EPHEMERAL = "ephemeral"


def _message_id(interaction: discord.Interaction) -> str | None:
    msg = getattr(interaction, "message", None)
    return str(msg.id) if msg is not None and getattr(msg, "id", None) else None


async def respond_to_signup_user(
    interaction: discord.Interaction,
    *,
    event_id: int,
    result: SignupResult,
    content: str | None = None,
    embed: discord.Embed | None = None,
    view: discord.ui.View | None = None,
) -> ResponseChannel:
    """DM the user through the ledger; fall back to an ephemeral <@user> reply."""
    user_id = interaction.user.id
    source_message_id = _message_id(interaction)
    channel_id = (
        str(interaction.channel_id)
        if getattr(interaction, "channel_id", None)
        else None
    )

    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True, thinking=True)
        log.info(
            "signup_interaction_deferred",
            system="discord",
            subsystem="interaction",
            tags=["events", "signup"],
            tags_csv="events,signup",
            user_id=user_id,
            event_id=event_id,
            channel_id=channel_id,
            source_message_id=source_message_id,
        )

    outcome = await send_interaction_dm(
        interaction,
        kind=DMKind.SIGNUP_CONFIRMATION,
        idempotency_key=signup_confirmation_key(interaction_id=interaction.id),
        subject=(DMSubject.EVENT, event_id),
        context={"result": result, "interaction_id": interaction.id},
        content=content,
        embed=embed,
        view=view,
    )

    if outcome in ("sent", "duplicate"):
        try:
            await interaction.delete_original_response()
            log.info(
                "signup_interaction_placeholder_deleted",
                system="discord",
                subsystem="interaction",
                tags=["events", "signup"],
                tags_csv="events,signup",
                user_id=user_id,
                event_id=event_id,
            )
        except discord.NotFound:
            pass
        channel = ResponseChannel.DM
    else:
        if outcome in ("failed", "unknown"):
            log.error(
                "signup_response_failed",
                system="discord",
                subsystem="interaction",
                tags=["events", "signup"],
                tags_csv="events,signup",
                user_id=user_id,
                event_id=event_id,
                channel_id=channel_id,
                source_message_id=source_message_id,
                dm_outcome=outcome,
            )
        mention = f"<@{user_id}>"
        text = f"{mention} {content}".strip() if content else mention
        # Webhook.send (followup) rejects a literal None view/embed: pass MISSING.
        await interaction.followup.send(
            content=text,
            embed=embed if embed is not None else MISSING,
            view=view if view is not None else MISSING,
            ephemeral=True,
        )
        channel = ResponseChannel.EPHEMERAL

    log.info(
        "signup_response_sent",
        system="discord",
        subsystem="interaction",
        tags=["events", "signup"],
        tags_csv="events,signup",
        channel=channel.value,
        fallback_to_ephemeral=(channel == ResponseChannel.EPHEMERAL),
        dm_outcome=outcome,
        user_id=user_id,
        event_id=event_id,
        channel_id=channel_id,
        source_message_id=source_message_id,
    )
    return channel


async def respond_to_signed_up(
    interaction: discord.Interaction,
    result: Mapping[str, Any] | SignupActionResponse,
    *,
    event_id: int,
    text: str | None = None,
) -> ResponseChannel:
    reply = signed_up_reply(result, event_id=event_id, text=text)
    return await respond_to_signup_user(
        interaction,
        event_id=event_id,
        result="signed_up",
        content=reply.content,
        embed=reply.embed,
        view=reply.view,
    )


async def respond_to_refusal(
    interaction: discord.Interaction,
    result: Mapping[str, Any] | SignupActionResponse,
    *,
    event_id: int,
) -> ResponseChannel:
    """Privately explain a refused signup and how to fix it."""
    reply = refusal_reply(result, event_id=event_id)
    return await respond_to_signup_user(
        interaction,
        event_id=event_id,
        result="refused",
        content=reply.content,
        embed=reply.embed,
        view=reply.view,
    )


@dataclass(frozen=True)
class ReactionRecipient:
    """The raw reaction's own user, message and per-event attempt token."""

    discord_user_id: str
    source_message_id: str
    attempt_id: str


async def respond_to_reaction_signup_user(
    recipient: ReactionRecipient,
    *,
    event_id: int,
    result: SignupResult,
    embed: discord.Embed,
    view: discord.ui.View | None = None,
) -> DMOutcome:
    """Privately DM a reaction outcome through the ledger; there is no fallback."""
    request = DMRequest(
        kind=DMKind.SIGNUP_CONFIRMATION,
        idempotency_key=reaction_signup_confirmation_key(
            attempt_id=recipient.attempt_id
        ),
        discord_user_id=recipient.discord_user_id,
        subject=(DMSubject.EVENT, event_id),
        context={
            "result": result,
            "source": "reaction",
            "source_message_id": recipient.source_message_id,
            "attempt_id": recipient.attempt_id,
        },
        embed=embed.to_dict(),
        components=view.to_components() if view and view.children else None,
        allowed_mentions={"parse": []},
    )
    outcome = await sync_to_async(send_dm, thread_sensitive=False)(request)
    log.info(
        "reaction_signup_response_sent",
        system="discord",
        subsystem="dm",
        tags=["events", "reaction"],
        tags_csv="events,reaction",
        event_id=event_id,
        discord_user_id=recipient.discord_user_id,
        source_message_id=recipient.source_message_id,
        attempt_id=recipient.attempt_id,
        result=result,
        dm_outcome=str(outcome.status),
        ledger_id=outcome.ledger_id,
    )
    return outcome
