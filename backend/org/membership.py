from collections.abc import Iterable

from django.contrib.auth.models import AnonymousUser
from django.db.models import Q

from app.models import CustomUser
from league.models import League
from org.discord_sync.fence import membership_fence
from org.discord_sync.gates import request_member_check, sync_enabled_for
from org.discord_sync.lifecycle import DEPARTURE_REASON, activate_membership
from org.models import Organization, OrgUser


def member_organization_ids(
    user: CustomUser,
    *,
    admin_org_ids: Iterable[int],
    staff_org_ids: Iterable[int],
) -> list[int]:
    memberships = list(
        OrgUser.objects.filter(user=user)
        .nocache()
        .values_list("organization_id", "is_active")
    )
    member_ids = {org_id for org_id, active in memberships if active}
    departed = {org_id for org_id, active in memberships if not active}
    league_org_ids = (
        League.objects.filter(
            Q(admins=user) | Q(staff=user), organization__isnull=False
        )
        .nocache()
        .values_list("organization_id", flat=True)
    )
    scoped = {*member_ids, *staff_org_ids, *league_org_ids} - departed
    return sorted({*admin_org_ids, *scoped})


def viewer_member_organization_ids(user: CustomUser | AnonymousUser) -> list[int]:
    """member_organization_ids for a request user, resolving admin and staff orgs itself."""
    if not user.is_authenticated:
        return []
    admin_ids = (
        Organization.objects.filter(Q(owner=user) | Q(admins=user))
        .nocache()
        .values_list("pk", flat=True)
    )
    staff_ids = (
        Organization.objects.filter(staff=user).nocache().values_list("pk", flat=True)
    )
    return member_organization_ids(
        user, admin_org_ids=admin_ids, staff_org_ids=staff_ids
    )


def resolve_or_create_org_user(user: CustomUser, organization: Organization) -> OrgUser:
    org_user, _ = OrgUser.objects.get_or_create(user=user, organization=organization)
    org_user.user = user
    return org_user


def member_access(
    user: CustomUser | AnonymousUser, can_view: bool
) -> dict[str, bool | int | None]:
    """Per-viewer member-list flag plus the viewer it was computed for."""
    return {
        "can_view_members": can_view,
        "members_viewer_pk": user.pk if user.is_authenticated else None,
    }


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
