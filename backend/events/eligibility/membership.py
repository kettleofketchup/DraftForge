"""Gather membership facts before a signup writes anything. May call Discord
(cached, bounded); never call it under the event row lock."""

from __future__ import annotations

import re
from collections.abc import Collection

from django.utils import timezone

from app.models import CustomUser
from discordbot.services.discord_members import (
    get_member_role_ids,
    remember_member_roles,
)
from events.constants import MembershipRequirement
from events.eligibility.context import MembershipFacts
from events.models import Event
from org.discord_sync.health import roster_trusted
from org.models import OrgUser

_SNOWFLAKE = re.compile(r"[0-9]{17,20}")


def requires_membership(event: Event) -> bool:
    return event.membership_requirement != MembershipRequirement.NONE


def _guild(event: Event) -> str | None:
    org = event.organization
    guild = str(org.discord_server_id or "") if org else ""
    return guild if _SNOWFLAKE.fullmatch(guild) else None


def membership_facts(
    event: Event,
    user: CustomUser | None,
    *,
    role_ids: Collection[str] | None = None,
    guild_id: str | None = None,
    network: bool = True,
) -> MembershipFacts | None:
    """``None`` when the event has no requirement. ``role_ids``/``guild_id``
    are what a Discord interaction reported; they count only for the org's
    own server. ``network=False`` reads only cached Discord data: use it
    inside a transaction."""
    mode = event.membership_requirement
    if mode == MembershipRequirement.NONE:
        return None
    if user is None or user.pk is None:
        return MembershipFacts(account_known=False)
    org_member = (
        event.organization_id is not None
        and OrgUser.objects.nocache()
        .active()
        .filter(user_id=user.pk, organization_id=event.organization_id)
        .exists()
    )
    if mode == MembershipRequirement.ORG_MEMBER:
        return MembershipFacts(org_member=org_member)
    guild = _guild(event)
    discord_id = str(user.discordId or "")
    if guild is None or not _SNOWFLAKE.fullmatch(discord_id):
        return MembershipFacts(org_member=org_member)
    if role_ids is not None and str(guild_id or "") == guild:
        roles = remember_member_roles(guild, discord_id, role_ids)
    elif (
        mode == MembershipRequirement.DISCORD_GUILD
        and org_member
        and roster_trusted(event.organization_id, guild, timezone.now())
    ):
        # A healthy membership sync deactivates anyone who left the server,
        # so an active member is in it. Absence may just be sync lag: look up.
        return MembershipFacts(org_member=True, in_guild=True)
    else:
        roles = get_member_role_ids(guild, discord_id, network=network)
    if roles is None:
        return MembershipFacts(org_member=org_member)
    return MembershipFacts(
        org_member=org_member, in_guild=roles.in_guild, role_ids=roles.role_ids
    )
