"""On-behalf sign-ups (rule ``on-behalf``): a member signs up another member."""

from __future__ import annotations

from dataclasses import replace

from app.models import CustomUser
from events.discord.providers.registry import get_signup_handler
from events.eligibility.checks.membership import membership_reasons
from events.eligibility.context import MembershipFacts, load_org_user
from events.eligibility.steam import event_requires_friend_id
from events.eligibility_contract.reasons import (
    EligibilityResult,
    FixKind,
    Reason,
    ReasonCode,
    Rule,
    Severity,
)
from events.models import Event
from org.display_names import org_display_name
from org.models import OrgUser

# Fixes the actor can act on for the member: the rest open the viewer's own account.
_ACTOR_FIXES: frozenset[str] = frozenset(
    {FixKind.WAIT_UNTIL, FixKind.CONTACT_HOST, FixKind.OPEN_TICKET}
)


def _block(code: ReasonCode, message: str) -> Reason:
    return Reason(code, Severity.BLOCK, Rule.ON_BEHALF, message)


def _org_name(event: Event) -> str:
    return event.organization.name if event.organization else "the organization"


def actor_reasons(
    event: Event, actor: CustomUser | None, facts: MembershipFacts | None
) -> list[Reason]:
    """Whether ``actor`` may sign up someone else for ``event``; None is an
    actor with no account."""
    if not event.allow_on_behalf_signups:
        return [
            _block(
                ReasonCode.ON_BEHALF_DISABLED,
                "This event doesn't allow signing up other members.",
            )
        ]
    member = (
        actor is not None
        and event.organization_id is not None
        and OrgUser.objects.nocache()
        .active()
        .filter(user_id=actor.pk, organization_id=event.organization_id)
        .exists()
    )
    if member and not membership_reasons(event, facts):
        return []
    return [
        _block(
            ReasonCode.ACTOR_NOT_MEMBER,
            f"Only members of {_org_name(event)} can sign up other members.",
        )
    ]


def unknown_target_reason() -> Reason:
    return _block(
        ReasonCode.ACCOUNT_UNKNOWN,
        "That member has no DraftForge account yet. They need to sign up "
        "themselves first.",
    )


def target_profile_reasons(event: Event, target: CustomUser) -> list[Reason]:
    """What the target must complete themselves: nobody can fill their signup
    form for them."""
    name = org_display_name(target, event.organization_id)
    reasons: list[Reason] = []
    org_user = load_org_user(event, target)
    handler = get_signup_handler(event.game_type)
    if org_user is None or not handler.profile_complete(org_user, event):
        reasons.append(
            _block(
                ReasonCode.PROFILE_INCOMPLETE,
                f"{name} needs to finish their game profile (rank and roles) "
                "on DraftForge before they can be signed up.",
            )
        )
    if event_requires_friend_id(event) and target.steam_account_id is None:
        reasons.append(
            _block(
                ReasonCode.STEAM_ID_MISSING,
                f"{name} needs to add their Steam Friend ID on DraftForge "
                "before they can be signed up.",
            )
        )
    return reasons


def for_actor(result: EligibilityResult) -> EligibilityResult:
    """The target's reasons without fixes that would act on the actor's account."""

    def strip(reason: Reason) -> Reason:
        fixes = tuple(f for f in reason.fixes if f.kind in _ACTOR_FIXES)
        return replace(reason, fix=fixes[0] if fixes else None, fixes=fixes)

    return EligibilityResult(tuple(strip(r) for r in result.reasons))
