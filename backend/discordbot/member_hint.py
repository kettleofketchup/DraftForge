"""The member's guild roles, sent with signup requests so members-only events
can check them without a Discord REST call."""

from typing import TypedDict

import discord


class MemberHint(TypedDict, total=False):
    member_role_ids: list[str]
    guild_id: str


def member_hint(user: object, guild_id: int | None) -> MemberHint:
    if guild_id is None or not isinstance(user, discord.Member):
        return {}
    return {
        "member_role_ids": [str(r.id) for r in user.roles if not r.is_default()],
        "guild_id": str(guild_id),
    }
