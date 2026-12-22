"""Signup-flow reply content for the gateway bot. No database access."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

import discord
from discord.utils import escape_markdown, escape_mentions
from django.conf import settings

from discordbot.refusals import build_fix_view, build_pending_embed, build_refusal_embed
from discordbot.schemas import ReactionResponse
from events.constants import SignupStatus
from events.eligibility_contract.schemas import SignupEventPresentation
from events.schemas import SignupActionResponse, signed_up_text

SignupResult = Literal[
    "signed_up", "tentative", "declined", "screenshot_saved", "refused"
]


def notice_line(notice: str) -> str:
    return f"⚠️ {notice}"


def with_notice(text: str, notice: str | None) -> str:
    """Append the unconfirmed Friend ID notice to a success reply."""
    return f"{text}\n{notice_line(notice)}" if notice else text


@dataclass(frozen=True)
class SignupReply:
    content: str | None
    embed: discord.Embed | None = None
    view: discord.ui.View | None = None


def signup_payload(
    result: Mapping[str, Any] | SignupActionResponse,
) -> SignupActionResponse:
    if isinstance(result, SignupActionResponse):
        return result
    return SignupActionResponse.model_validate(dict(result))


def event_fallback(event_id: int) -> SignupEventPresentation:
    return SignupEventPresentation(
        event_id=event_id,
        title="this event",
        url=f"{settings.SITE_URL.rstrip('/')}/events/{event_id}",
    )


def presentation(
    payload: SignupActionResponse, event_id: int
) -> SignupEventPresentation:
    return payload.event if payload.event is not None else event_fallback(event_id)


def signed_up_reply(
    result: Mapping[str, Any] | SignupActionResponse,
    *,
    event_id: int,
    text: str | None = None,
    prefix: str = "",
) -> SignupReply:
    """Success text, plus the reasons a pending RSVP is waiting on staff for."""
    payload = signup_payload(result)
    event = presentation(payload, event_id)
    status = payload.status or ""
    pending = status == SignupStatus.PENDING_APPROVAL and bool(payload.reasons)
    labels = None if pending else payload.unmet_labels
    content = with_notice(
        f"✅ {text or prefix + signed_up_text(status, labels)}", payload.notice
    )
    if event.confirmation_note:
        content = f"{content}\n{event.confirmation_note}"
    if not pending:
        return SignupReply(content)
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
    payload = signup_payload(result)
    if not payload.reasons:
        return SignupReply(f"❌ {payload.message or 'We could not sign you up.'}")
    event = presentation(payload, payload.event_id or event_id)
    return SignupReply(
        None,
        build_refusal_embed(payload.reasons, event),
        build_fix_view(payload.reasons, event),
    )


def on_behalf_reply(
    result: Mapping[str, Any] | SignupActionResponse, *, event_id: int
) -> SignupReply:
    """The actor's private answer after signing up another member."""
    payload = signup_payload(result)
    event = presentation(payload, payload.event_id or event_id)
    name = escape_mentions(escape_markdown(payload.target_name or "the member"))
    if payload.action == "signed_up":
        pending = payload.status == SignupStatus.PENDING_APPROVAL
        state = (
            "Their RSVP is pending staff approval."
            if pending
            else f"Status: **{payload.status}**."
        )
        title = escape_mentions(escape_markdown(event.title))
        return SignupReply(
            f"✅ Signed up **{name}** for **{title}**. {state} "
            "They'll get a DM saying you signed them up."
        )
    if payload.action == "refused" and payload.reasons:
        return SignupReply(
            None,
            build_refusal_embed(
                payload.reasons, event, target_name=payload.target_name
            ),
            build_fix_view(payload.reasons, event),
        )
    return SignupReply(f"❌ {payload.message or 'Something went wrong.'}")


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


def reaction_reachability_reply(result: ReactionResponse) -> SignupReply | None:
    """The reachability check for a successful reaction signup, when the event has one."""
    event = result.event
    if not result.success or event is None or not event.reachability_check:
        return None
    text = f"✅ You're signed up for **{event.title}**. Status: **{result.detail}**"
    lines = [text, *([event.confirmation_note] if event.confirmation_note else [])]
    return SignupReply("\n".join([*lines, event.url]))
