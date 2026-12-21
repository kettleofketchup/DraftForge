"""Deprecated re-export shim (#512): signup replies moved to ``notifications``.

Use ``notifications.interaction`` (``reply_to_member``, ``reply_to_signup``,
``reply_to_reaction``) and ``notifications.signup_replies``. Remove after one
release.
"""

import discord

from notifications.interaction import (
    ReactionRecipient,
    ResponseChannel,
    reply_refused,
    reply_signed_up,
    reply_to_reaction,
    reply_to_signup,
)
from notifications.signup_replies import (
    SignupReply,
    SignupResult,
    event_fallback,
    notice_line,
    reaction_reply,
    refusal_reply,
    signed_up_reply,
    with_notice,
)

respond_to_signed_up = reply_signed_up
respond_to_refusal = reply_refused


async def respond_to_signup_user(
    interaction: discord.Interaction,
    *,
    event_id: int,
    result: SignupResult,
    content: str | None = None,
    embed: discord.Embed | None = None,
    view: discord.ui.View | None = None,
) -> ResponseChannel:
    return await reply_to_signup(
        interaction,
        event=event_fallback(event_id),
        result=result,
        reply=SignupReply(content, embed, view),
    )


__all__ = [
    "ReactionRecipient",
    "ResponseChannel",
    "SignupReply",
    "SignupResult",
    "notice_line",
    "reaction_reply",
    "refusal_reply",
    "reply_to_reaction",
    "respond_to_refusal",
    "respond_to_signed_up",
    "respond_to_signup_user",
    "signed_up_reply",
    "with_notice",
]
