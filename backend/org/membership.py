from collections.abc import Iterable

from django.contrib.auth.models import AnonymousUser
from django.db.models import Q

from app.cache_utils import invalidate_after_commit
from app.models import CustomUser
from league.models import League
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
    if drop.is_active and not keep.is_active:
        keep.is_active = True
        keep.deactivated_at = None
        keep.deactivation_reason = ""
        keep.save(update_fields=["is_active", "deactivated_at", "deactivation_reason"])
        invalidate_after_commit(keep)
