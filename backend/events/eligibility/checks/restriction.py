"""Member RSVP restrictions: under ``maybe_only`` a restricted member may only
sign up as Maybe; under ``block`` they may not sign themselves up at all.
Staff placements are never restricted."""

from __future__ import annotations

import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from events.constants import Commitment, RestrictedMemberPolicy
from events.eligibility.context import EvalContext
from events.eligibility_contract.reasons import Reason, ReasonCode, Rule, Severity
from events.models import Event
from org.restrictions.queries import active_restriction

MAYBE_ONLY_MESSAGE = "Your RSVPs for this organization are limited to Maybe"
BLOCK_MESSAGE = "Your RSVPs for this organization are on hold"


def _until(event: Event, expires_at: datetime.datetime) -> str:
    org = event.organization
    try:
        zone = ZoneInfo(org.timezone if org else "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    local = expires_at.astimezone(zone)
    return f"{local:%b} {local.day}, {local.year}"


def check_restriction(ctx: EvalContext) -> list[Reason]:
    policy = ctx.event.restricted_member_policy
    if (
        policy == RestrictedMemberPolicy.IGNORE
        or ctx.org_user is None
        or ctx.for_staff_placement
    ):
        return []
    if policy == RestrictedMemberPolicy.MAYBE_ONLY and ctx.intent == Commitment.MAYBE:
        return []
    restriction = active_restriction(ctx.org_user, ctx.now)
    if restriction is None:
        return []
    maybe_only = policy == RestrictedMemberPolicy.MAYBE_ONLY
    message = MAYBE_ONLY_MESSAGE if maybe_only else BLOCK_MESSAGE
    expires = restriction.expires_at
    if expires is not None:
        message += f" until {_until(ctx.event, expires)}"
    return [
        Reason(
            code=ReasonCode.RSVP_RESTRICTED,
            severity=Severity.BLOCK,
            rule=Rule.RSVP_RESTRICTED_MAYBE_ONLY
            if maybe_only
            else Rule.RSVP_RESTRICTED_BLOCK,
            message=f"{message}.",
            params={
                "policy": str(policy),
                "expires_at": expires.isoformat().replace("+00:00", "Z")
                if expires
                else None,
            },
        )
    ]
