"""Members-only signups (RS-13): who counts as a member is the event's
``membership_requirement``; the facts come from events.eligibility.membership."""

from __future__ import annotations

from events.constants import MembershipRequirement
from events.eligibility.context import EvalContext, MembershipFacts
from events.eligibility_contract.reasons import Reason, ReasonCode, Rule, Severity
from events.models import Event


def _org_name(event: Event) -> str:
    org = event.organization
    return org.name if org else "the organization"


def _reason(code: ReasonCode, message: str, mode: str) -> Reason:
    return Reason(
        code=code,
        severity=Severity.BLOCK,
        rule=Rule.MEMBERSHIP_ONLY,
        message=message,
        params={"requirement": mode},
    )


def membership_reasons(event: Event, facts: MembershipFacts | None) -> list[Reason]:
    mode = event.membership_requirement
    if facts is None or mode == MembershipRequirement.NONE:
        return []
    org = _org_name(event)
    if not facts.account_known:
        return [
            _reason(
                ReasonCode.ACCOUNT_UNKNOWN,
                f"We couldn't find a DraftForge account for you, and only members "
                f"of {org} can sign up for this event.",
                mode,
            )
        ]
    not_member = _reason(
        ReasonCode.NOT_A_MEMBER,
        f"Only members of {org} with a qualifying Discord role can sign up "
        "for this event."
        if mode == MembershipRequirement.DISCORD_ROLE
        else f"Only members of {org} can sign up for this event.",
        mode,
    )
    unverified = _reason(
        ReasonCode.MEMBERSHIP_UNVERIFIED,
        f"We couldn't check your membership in the {org} Discord server.",
        mode,
    )
    if mode == MembershipRequirement.ORG_MEMBER:
        return [] if facts.org_member else [not_member]
    if mode == MembershipRequirement.DISCORD_GUILD:
        if facts.in_guild is None:
            return [unverified]
        return [] if facts.in_guild else [not_member]
    if facts.in_guild is False:
        return [not_member]
    if facts.role_ids is None:
        return [unverified]
    wanted = {str(r) for r in event.membership_discord_role_ids or ()}
    return [] if wanted & facts.role_ids else [not_member]


def check_membership(ctx: EvalContext) -> list[Reason]:
    if ctx.for_staff_placement:
        return []
    return membership_reasons(ctx.event, ctx.membership)
