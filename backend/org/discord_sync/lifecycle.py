from typing import Literal
from uuid import UUID

from django.db.models import Q
from django.utils import timezone

from app.models import CustomUser
from org.discord_sync.downstream import after_membership_change
from org.discord_sync.fence import membership_fence, require_membership_fence
from org.discord_sync.gates import request_member_check, sync_enabled_for
from org.models import Organization, OrgLog, OrgUser
from telemetry.logging import get_logger

log = get_logger(__name__)

Transition = Literal[
    "added", "reactivated", "deactivated", "tombstoned", "protected", "unchanged"
]
DEPARTURE_REASON = "discord_departure"


def is_protected(org_id: int, user_id: int) -> bool:
    return (
        Organization.objects.nocache()
        .filter(Q(owner_id=user_id) | Q(admins=user_id), pk=org_id)
        .exists()
    )


def _locked_member(org: Organization, user: CustomUser) -> OrgUser | None:
    return (
        OrgUser.objects.nocache()
        .select_for_update()
        .filter(organization=org, user=user)
        .first()
    )


def _audit(
    org: Organization, user: CustomUser, action: str, details: dict[str, object]
) -> None:
    OrgLog.objects.create(
        organization=org, actor=None, action=action, target_user=user, details=details
    )


def activate_membership(
    org: Organization,
    user: CustomUser,
    *,
    origin: str,
    nickname: str | None = None,
    run_id: UUID | None = None,
) -> tuple[OrgUser, Transition]:
    require_membership_fence(org.pk)
    member = _locked_member(org, user)
    transition: Transition
    if member is None:
        member = OrgUser.objects.create(
            organization=org, user=user, guild_nickname=nickname
        )
        transition = "added"
    elif not member.is_active:
        member.is_active = True
        member.deactivated_at = None
        member.deactivation_reason = ""
        fields = ["is_active", "deactivated_at", "deactivation_reason"]
        if nickname is not None:
            member.guild_nickname = nickname
            fields.append("guild_nickname")
        member.save(update_fields=fields)
        transition = "reactivated"
    else:
        if nickname is not None and member.guild_nickname != nickname:
            member.guild_nickname = nickname
            member.save(update_fields=["guild_nickname"])
        return member, "unchanged"
    _audit(
        org,
        user,
        f"discord_sync_{transition}",
        {"origin": origin, "run_id": str(run_id) if run_id else None},
    )
    after_membership_change(org.pk, [user.pk], transition)
    log.info(
        "membership_activated",
        system="discord",
        subsystem="members",
        org_id=org.pk,
        user_id=user.pk,
        run_id=str(run_id) if run_id else None,
        transition=transition,
        origin=origin,
    )
    return member, transition


def deactivate_membership(
    org: Organization, user: CustomUser, *, run_id: UUID | None, generation: int
) -> Transition:
    require_membership_fence(org.pk)
    if is_protected(org.pk, user.pk):
        ensure_active_for_protected(org, user)
        return "protected"
    member = _locked_member(org, user)
    if member is not None and not member.is_active:
        return "unchanged"
    now = timezone.now()
    transition: Transition
    if member is None:
        OrgUser.objects.create(
            organization=org,
            user=user,
            is_active=False,
            deactivated_at=now,
            deactivation_reason=DEPARTURE_REASON,
        )
        transition = "tombstoned"
    else:
        member.is_active = False
        member.deactivated_at = now
        member.deactivation_reason = DEPARTURE_REASON
        member.guild_nickname = None
        member.save(
            update_fields=[
                "is_active",
                "deactivated_at",
                "deactivation_reason",
                "guild_nickname",
            ]
        )
        transition = "deactivated"
    revoked = {
        "staff": int(org.staff.nocache().filter(pk=user.pk).exists()),
        "promoters": int(org.promoters.nocache().filter(pk=user.pk).exists()),
    }
    org.staff.remove(user)
    org.promoters.remove(user)
    _audit(
        org,
        user,
        "discord_sync_deactivated",
        {
            "generation": generation,
            "run_id": str(run_id) if run_id else None,
            "reason": DEPARTURE_REASON,
            "revoked": revoked,
        },
    )
    after_membership_change(org.pk, [user.pk], transition)
    log.info(
        "membership_deactivated",
        system="discord",
        subsystem="members",
        org_id=org.pk,
        user_id=user.pk,
        run_id=str(run_id) if run_id else None,
        generation=generation,
        transition=transition,
        revoked_staff=revoked["staff"],
        revoked_promoters=revoked["promoters"],
    )
    return transition


def ensure_active_for_protected(org: Organization, user: CustomUser) -> Transition:
    require_membership_fence(org.pk)
    if not is_protected(org.pk, user.pk):
        return "unchanged"
    _, transition = activate_membership(org, user, origin="protected")
    return transition


def preserve_merged_membership(drop: OrgUser, keep: OrgUser) -> None:
    if not drop.is_active or keep.is_active:
        return
    org = keep.organization
    user = CustomUser.objects.nocache().get(pk=keep.user_id)
    with membership_fence(org.pk):
        if (
            keep.deactivation_reason == DEPARTURE_REASON
            and user.discordId
            and sync_enabled_for(org.pk)
        ):
            request_member_check(org, user, origin="grant")
        else:
            activate_membership(org, user, origin="merge")
    keep.refresh_from_db(
        fields=["is_active", "deactivated_at", "deactivation_reason", "guild_nickname"]
    )
