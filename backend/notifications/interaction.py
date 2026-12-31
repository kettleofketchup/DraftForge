"""The interaction member-message choke point: plan, DM through the ledger or reply ephemerally, record.

No database access: the gateway bot plans and records over the internal API
(``notifications.internal_client``) and sends through ``discordbot.dm.gateway``.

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
from typing import Any

import discord
from asgiref.sync import sync_to_async
from discord.utils import MISSING

from discordbot.dm.gateway import GatewayDMResult, send_interaction_dm
from discordbot.dm.keys import reaction_signup_confirmation_key, signup_confirmation_key
from discordbot.dm.send import DMOutcome, DMRequest, send_dm
from discordbot.models import DMStatus, DMSubject
from events.eligibility_contract.schemas import SignupEventPresentation
from events.schemas import SignupActionResponse
from notifications.delivery_map import delivery_status_for, dm_kind_for
from notifications.dispatch import (
    PLAN_UNAVAILABLE,
    SUPPRESSED,
    MemberDM,
    Recipient,
    send_member_message,
)
from notifications.internal_client import (
    plan_deliveries_remote,
    record_results_remote,
)
from notifications.models.delivery import DeliveryStatus
from notifications.registry import MessageKey
from notifications.schemas import PlanItem, PlanResponse, RecipientRef, ResultBody
from notifications.signup_replies import (
    SignupReply,
    SignupResult,
    presentation,
    refusal_reply,
    signed_up_reply,
    signup_payload,
)
from telemetry.logging import get_logger

log = get_logger(__name__)

_LOG = {
    "system": "discord",
    "subsystem": "interaction",
    "tags": ["events", "signup"],
    "tags_csv": "events,signup",
}
DM_CLOSED = 50007
UNREACHABLE_NOTICE = (
    "We couldn't DM you. Allow direct messages from this server's members "
    "to get your sign-up details."
)
_RESEND_STATUSES: frozenset[str] = frozenset(
    {DeliveryStatus.PENDING, DeliveryStatus.FAILED}
)


class ResponseChannel(Enum):
    DM = "dm"
    EPHEMERAL = "ephemeral"


def signup_reply_key(
    result: SignupResult, event: SignupEventPresentation
) -> MessageKey:
    """The reachability check for a signup on an event whose ready check DMs."""
    if result == "signed_up" and event.reachability_check:
        return MessageKey.RSVP_REACHABILITY_CHECK
    return MessageKey.RSVP_SIGNUP_RECEIPT


def _message_id(interaction: discord.Interaction) -> str | None:
    msg = getattr(interaction, "message", None)
    return str(msg.id) if msg is not None and getattr(msg, "id", None) else None


def _sends(item: PlanItem) -> bool:
    if item.outcome == "send":
        return True
    return (
        item.outcome == "duplicate"
        and item.existing_status in _RESEND_STATUSES
        and item.decision == "send"
    )


def _sent_result(item: PlanItem, sent: GatewayDMResult) -> ResultBody | None:
    if item.delivery_id is None:
        return None
    pending = (
        item.existing_status or DeliveryStatus.PENDING
        if item.outcome == "duplicate"
        else DeliveryStatus.PENDING
    )
    if sent.outcome == "sent":
        status: str | None = DeliveryStatus.SENT
    elif sent.outcome == "duplicate":
        status = delivery_status_for(
            "duplicate",
            ledger_status=None
            if sent.ledger_status is None
            else str(sent.ledger_status),
            delivery_status=pending,
        )
        return (
            None
            if status is None
            else ResultBody(
                delivery_id=item.delivery_id, status=status, dm_id=sent.ledger_id
            )
        )
    else:
        status = delivery_status_for(sent.outcome)
    if status is None:
        return None
    return ResultBody(
        delivery_id=item.delivery_id,
        status=status,
        error_code=sent.error_code,
        http_status=sent.http_status,
        dm_id=sent.ledger_id,
    )


async def _ephemeral(
    interaction: discord.Interaction,
    content: str | None,
    embed: discord.Embed | None,
    view: discord.ui.View | None,
) -> None:
    mention = f"<@{interaction.user.id}>"
    text = f"{mention} {content}".strip() if content else mention
    # Webhook.send (followup) rejects a literal None view/embed: pass MISSING.
    await interaction.followup.send(
        content=text,
        embed=embed if embed is not None else MISSING,
        view=view if view is not None else MISSING,
        ephemeral=True,
    )


async def _plan(
    key: MessageKey, interaction: discord.Interaction, event: SignupEventPresentation
) -> PlanResponse | None:
    return await sync_to_async(plan_deliveries_remote, thread_sensitive=False)(
        key,
        [RecipientRef(discord_id=str(interaction.user.id))],
        organization_id=None,
        event_id=event.event_id,
        dedupe_scope=f"interaction:{interaction.id}",
    )


async def _record(result: ResultBody | None) -> None:
    if result is not None:
        await sync_to_async(record_results_remote, thread_sensitive=False)([result])


async def reply_to_member(
    interaction: discord.Interaction,
    key: MessageKey,
    *,
    event: SignupEventPresentation,
    result: SignupResult,
    content: str | None = None,
    embed: discord.Embed | None = None,
    view: discord.ui.View | None = None,
) -> ResponseChannel:
    """Reply privately: a DM through the ledger when policy allows, else ephemeral.

    Writes one MessageDelivery per reply when the member is known; see
    docs/development/notifications.md for the outcome table.
    """
    user_id = interaction.user.id
    fields = {
        **_LOG,
        "user_id": user_id,
        "event_id": event.event_id,
        "message_key": str(key),
        "channel_id": str(interaction.channel_id)
        if getattr(interaction, "channel_id", None)
        else None,
        "source_message_id": _message_id(interaction),
    }
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=True, thinking=True)
        log.info("signup_interaction_deferred", **fields)

    plan = await _plan(key, interaction, event)
    item = plan.items[0] if plan is not None else None
    fallback = plan.dm_fallback_ephemeral if plan is not None else True
    outcome: str
    unplanned = item is None or item.outcome == "unknown_recipient"
    if unplanned or _sends(item):
        sent = await send_interaction_dm(
            interaction,
            kind=dm_kind_for(key),
            idempotency_key=signup_confirmation_key(interaction_id=interaction.id),
            subject=(DMSubject.EVENT, event.event_id),
            context={"result": result, "interaction_id": interaction.id},
            content=content,
            embed=embed,
            view=view,
        )
        outcome = sent.outcome
        record = None if item is None else _sent_result(item, sent)
        delivered = outcome == "sent" or (
            outcome == "duplicate" and sent.ledger_status == DMStatus.SENT
        )
        if outcome == "forbidden" and item is not None and item.delivery_id is not None:
            record = ResultBody(
                delivery_id=item.delivery_id,
                status=DeliveryStatus.EPHEMERAL_FALLBACK
                if fallback
                else DeliveryStatus.FAILED,
                error_code=sent.error_code or DM_CLOSED,
                http_status=sent.http_status,
                dm_id=sent.ledger_id,
            )
        if delivered:
            await _record(record)
            try:
                await interaction.delete_original_response()
                log.info("signup_interaction_placeholder_deleted", **fields)
            except discord.NotFound:
                pass
            log.info(
                "signup_response_sent",
                **fields,
                channel=ResponseChannel.DM.value,
                fallback_to_ephemeral=False,
                dm_outcome=outcome,
            )
            return ResponseChannel.DM
        if outcome in ("failed", "unknown"):
            log.error("signup_response_failed", **fields, dm_outcome=outcome)
    elif item.outcome == "suppressed_opt_out" and item.delivery_id is not None:
        outcome = "suppressed_opt_out"
        record = ResultBody(
            delivery_id=item.delivery_id,
            status=DeliveryStatus.EPHEMERAL_OPTED_OUT,
        )
    else:
        outcome = item.outcome
        record = None

    if outcome == "forbidden" and not fallback:
        await _ephemeral(interaction, UNREACHABLE_NOTICE, None, None)
    else:
        await _ephemeral(interaction, content, embed, view)
    await _record(record)
    log.info(
        "signup_response_sent",
        **fields,
        channel=ResponseChannel.EPHEMERAL.value,
        fallback_to_ephemeral=True,
        dm_outcome=outcome,
        dm_fallback_ephemeral=fallback,
    )
    return ResponseChannel.EPHEMERAL


async def reply_to_signup(
    interaction: discord.Interaction,
    *,
    event: SignupEventPresentation,
    result: SignupResult,
    reply: SignupReply,
) -> ResponseChannel:
    return await reply_to_member(
        interaction,
        signup_reply_key(result, event),
        event=event,
        result=result,
        content=reply.content,
        embed=reply.embed,
        view=reply.view,
    )


async def reply_signed_up(
    interaction: discord.Interaction,
    result: Mapping[str, Any] | SignupActionResponse,
    *,
    event_id: int,
    text: str | None = None,
) -> ResponseChannel:
    payload = signup_payload(result)
    return await reply_to_signup(
        interaction,
        event=presentation(payload, event_id),
        result="signed_up",
        reply=signed_up_reply(payload, event_id=event_id, text=text),
    )


async def reply_refused(
    interaction: discord.Interaction,
    result: Mapping[str, Any] | SignupActionResponse,
    *,
    event_id: int,
    view: discord.ui.View | None = None,
) -> ResponseChannel:
    """Privately explain a refused signup; ``view`` replaces the fix links."""
    payload = signup_payload(result)
    reply = refusal_reply(payload, event_id=event_id)
    if view is not None:
        reply = SignupReply(reply.content, reply.embed, view)
    return await reply_to_signup(
        interaction,
        event=presentation(payload, payload.event_id or event_id),
        result="refused",
        reply=reply,
    )


@dataclass(frozen=True)
class ReactionRecipient:
    """The raw reaction's own user, message and per-event attempt token."""

    discord_user_id: str
    source_message_id: str
    attempt_id: str


async def reply_to_reaction(
    recipient: ReactionRecipient,
    *,
    event: SignupEventPresentation,
    result: SignupResult,
    reply: SignupReply,
) -> DMOutcome | None:
    """DM a reaction outcome through ``send_member_message``; there is no ephemeral.

    A reactor with no DraftForge account (refused before one exists), or one
    the backend could not plan, is DMed through the ledger directly with no
    delivery record.
    """
    key = signup_reply_key(result, event)
    components = (
        reply.view.to_components() if reply.view and reply.view.children else None
    )

    def message() -> MemberDM:
        return MemberDM(
            idempotency_key=reaction_signup_confirmation_key(
                attempt_id=recipient.attempt_id
            ),
            subject=(DMSubject.EVENT, event.event_id),
            context={
                "result": result,
                "source": "reaction",
                "source_message_id": recipient.source_message_id,
                "attempt_id": recipient.attempt_id,
            },
            content=reply.content,
            embed=reply.embed.to_dict() if reply.embed is not None else None,
            components=components,
            allowed_mentions={"parse": []},
        )

    summary = await sync_to_async(send_member_message, thread_sensitive=False)(
        key,
        [Recipient(discord_id=recipient.discord_user_id)],
        organization_id=None,
        event_id=event.event_id,
        dedupe_scope=f"reaction:{recipient.attempt_id}",
        render=lambda _r, _t: message(),
    )
    [sent] = summary.results
    outcome = sent.outcome
    # A reaction has no ephemeral reply, so an answer the member asked for by
    # reacting (a refusal or pending reasons) is DMed even when opted out.
    answer = reply.embed is not None and sent.status == SUPPRESSED
    if answer or sent.status in ("unknown_recipient", PLAN_UNAVAILABLE):
        dm = message()
        outcome = await sync_to_async(send_dm, thread_sensitive=False)(
            DMRequest(
                kind=dm_kind_for(key),
                idempotency_key=dm.idempotency_key,
                discord_user_id=recipient.discord_user_id,
                subject=dm.subject,
                context=dm.context,
                content=dm.content,
                embed=dm.embed,
                components=dm.components,
                allowed_mentions=dm.allowed_mentions,
            )
        )
    log.info(
        "reaction_signup_response_sent",
        system="discord",
        subsystem="dm",
        tags=["events", "reaction"],
        tags_csv="events,reaction",
        event_id=event.event_id,
        message_key=str(key),
        discord_user_id=recipient.discord_user_id,
        source_message_id=recipient.source_message_id,
        attempt_id=recipient.attempt_id,
        result=result,
        plan_outcome=sent.status,
        dm_outcome=None if outcome is None else str(outcome.status),
        ledger_id=None if outcome is None else outcome.ledger_id,
    )
    return outcome
