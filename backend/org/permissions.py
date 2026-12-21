"""Organization permission helpers."""

from collections.abc import Callable, Collection, Mapping
from typing import Any

from django.contrib.auth.models import AnonymousUser
from django.db.models import Exists, OuterRef, Q
from rest_framework import permissions
from rest_framework.request import Request

from app.models import CustomUser
from league.models import League
from org.discord_sync.access import is_departed_org_member, not_departed_q
from org.features import FeatureKey, org_has_feature
from org.models import Organization, OrgUser
from user.permissions import is_site_admin


def is_org_owner(user: CustomUser | AnonymousUser, obj: Any) -> bool:
    """Check if user is the org owner.

    Args:
        user: The user to check
        obj: Either an Organization object, or any object with an .organization attribute
    """
    if not user.is_authenticated:
        return False

    organization = getattr(obj, "organization", obj)

    return organization.owner_id == user.pk


def has_org_admin_access(user: CustomUser | AnonymousUser, obj: Any) -> bool:
    """Check if user is a site admin, org owner, or org admin.

    Site admin = ``is_staff || is_superuser`` (matches the frontend
    permission-hook convention so the gate is identical on both sides).

    Args:
        user: The user to check
        obj: Either an Organization object, or any object with an .organization attribute
    """
    if not user.is_authenticated:
        return False

    # Handle objects that have an organization attribute (e.g., ProfileClaimRequest)
    organization = getattr(obj, "organization", obj)

    return (
        user.is_staff
        or user.is_superuser
        or is_org_owner(user, organization)
        or organization.admins.filter(pk=user.pk).exists()
    )


def has_org_staff_access(user: CustomUser | AnonymousUser, obj: Any) -> bool:
    """Check org staff access for site admins, org owners, admins, or staff.

    Args:
        user: The user to check
        obj: Either an Organization object, or any object with an .organization attribute
    """
    if not user.is_authenticated:
        return False

    organization = getattr(obj, "organization", obj)

    if has_org_admin_access(user, obj):
        return True
    departed = OrgUser.objects.nocache().filter(
        organization_id=organization.pk, user_id=OuterRef("pk"), is_active=False
    )
    return (
        organization.staff.nocache()
        .filter(pk=user.pk)
        .filter(~Exists(departed))
        .exists()
    )


def is_org_role_holder(
    user: CustomUser | AnonymousUser, organization: Organization | int
) -> bool:
    """Owner, admin, staff or promoter of the org. No site-admin shortcut."""
    if not user.is_authenticated:
        return False
    org_pk = organization if isinstance(organization, int) else organization.pk
    uid = user.pk
    return (
        Organization.objects.nocache()
        .filter(pk=org_pk)
        .filter(
            org_admin_q(uid)
            | (
                not_departed_q(uid)
                & (
                    Exists(
                        Organization.staff.through.objects.filter(
                            organization_id=OuterRef("pk"), customuser_id=uid
                        )
                    )
                    | Exists(
                        Organization.promoters.through.objects.filter(
                            organization_id=OuterRef("pk"), customuser_id=uid
                        )
                    )
                )
            )
        )
        .exists()
    )


def _is_active_member(user: object) -> bool:
    """A real, active account; service principals never sit on a roster."""
    return isinstance(user, CustomUser) and user.is_active


def _on_org_roster(
    user: CustomUser | AnonymousUser, org: Organization, roster_q: Callable[[int], Q]
) -> bool:
    if not _is_active_member(user):
        return False
    return (
        Organization.objects.nocache()
        .filter(pk=org.pk)
        .filter(roster_q(user.pk))
        .exists()
    )


def is_org_roster_admin(user: CustomUser | AnonymousUser, org: Organization) -> bool:
    """Owner or org admin. No site-admin shortcut."""
    return _on_org_roster(user, org, org_admin_q)


def is_org_roster_staff(user: CustomUser | AnonymousUser, org: Organization) -> bool:
    """Owner, org admin or org staff. No site-admin shortcut."""
    return _on_org_roster(user, org, org_staff_q)


def roster_staff_org_ids(
    user: CustomUser | AnonymousUser, org_ids: Collection[int]
) -> set[int]:
    """The orgs among `org_ids` where is_org_roster_staff holds, in one query."""
    if not org_ids or not _is_active_member(user):
        return set()
    return set(
        Organization.objects.nocache()
        .filter(pk__in=org_ids)
        .filter(org_staff_q(user.pk))
        .values_list("pk", flat=True)
    )


def has_org_promoter_access(
    user: CustomUser | AnonymousUser, organization: Organization | int
) -> bool:
    return org_has_feature(organization, FeatureKey.PROMOTION) and (
        is_site_admin(user) or is_org_role_holder(user, organization)
    )


def can_view_org_members(
    user: CustomUser | AnonymousUser, organization: Organization | int
) -> bool:
    """Active org staff and staff of the org's leagues; plain members
    only while the member list isn't private. One uncached query."""
    if not user.is_authenticated:
        return False
    if user.is_staff or user.is_superuser:
        return True
    org_pk = organization if isinstance(organization, int) else organization.pk
    return (
        Organization.objects.nocache()
        .filter(pk=org_pk)
        .filter(org_members_visible_q(user.pk))
        .exists()
    )


def org_admin_q(uid: int) -> Q:
    """Organization rows where `uid` is owner or admin (no site-admin shortcut)."""
    return Q(owner_id=uid) | Exists(
        Organization.admins.through.objects.filter(
            organization_id=OuterRef("pk"), customuser_id=uid
        )
    )


def org_staff_q(uid: int) -> Q:
    """Organization rows where `uid` is owner, admin or staff (no site-admin shortcut)."""
    return org_admin_q(uid) | (
        not_departed_q(uid)
        & Exists(
            Organization.staff.through.objects.filter(
                organization_id=OuterRef("pk"), customuser_id=uid
            )
        )
    )


def org_members_visible_q(uid: int) -> Q:
    """Organization rows whose member list `uid` may view (can_view_org_members
    without the site-admin shortcut)."""
    league_staff = League.objects.filter(organization_id=OuterRef("pk")).filter(
        Q(admins__pk=uid) | Q(staff__pk=uid)
    )
    member = OrgUser.objects.active().filter(
        organization_id=OuterRef("pk"), user_id=uid
    )
    return org_admin_q(uid) | (
        not_departed_q(uid)
        & (
            Exists(
                Organization.staff.through.objects.filter(
                    organization_id=OuterRef("pk"), customuser_id=uid
                )
            )
            | Exists(league_staff)
            | (Q(members_private=False) & Exists(member))
        )
    )


def _payload_lists_user(user: CustomUser, data: Mapping[str, Any]) -> bool:
    owner = data.get("owner")
    if isinstance(owner, Mapping) and owner.get("pk") == user.pk:
        return True
    return any(
        entry.get("pk") == user.pk
        for key in ("admins", "staff")
        for entry in data.get(key) or ()
    )


def _payload_has_user(user: CustomUser, entries: Any) -> bool:
    return any(entry.get("pk") == user.pk for entry in entries or ())


def org_admin_staff_from_payload(
    user: CustomUser | AnonymousUser, data: Mapping[str, Any]
) -> tuple[bool, bool]:
    """(has_org_admin_access, has_org_staff_access) read from a serialized
    OrganizationSerializer payload instead of the database."""
    if not user.is_authenticated:
        return False, False
    owner = data.get("owner")
    is_admin = (
        is_site_admin(user)
        or (isinstance(owner, Mapping) and owner.get("pk") == user.pk)
        or _payload_has_user(user, data.get("admins"))
    )
    is_staff = is_admin or (
        _payload_has_user(user, data.get("staff"))
        and not is_departed_org_member(user, data.get("pk"))
    )
    return is_admin, is_staff


def can_view_org_members_from_payload(
    user: CustomUser | AnonymousUser, data: Mapping[str, Any]
) -> bool:
    """can_view_org_members for a serialized OrganizationSerializer payload,
    skipping the query only for site admins and listed org owners/admins."""
    if not user.is_authenticated:
        return False
    if org_admin_staff_from_payload(user, data)[1]:
        return True
    return can_view_org_members(user, data["pk"])


class IsOrgOwner(permissions.BasePermission):
    """Permission check for organization owner access."""

    def has_permission(self, request: Request, view: object) -> bool:
        """Allow authenticated users to proceed to object-level check."""
        return request.user and request.user.is_authenticated

    def has_object_permission(self, request: Request, view: object, obj: Any) -> bool:
        return is_org_owner(request.user, obj) or request.user.is_superuser


class IsOrgAdmin(permissions.BasePermission):
    """Permission check for organization admin access."""

    def has_permission(self, request: Request, view: object) -> bool:
        """Allow authenticated users to proceed to object-level check."""
        return request.user and request.user.is_authenticated

    def has_object_permission(self, request: Request, view: object, obj: Any) -> bool:
        return has_org_admin_access(request.user, obj)


class IsOrgStaff(permissions.BasePermission):
    """Permission check for organization staff access (includes admins)."""

    def has_permission(self, request: Request, view: object) -> bool:
        """Allow authenticated users to proceed to object-level check."""
        return request.user and request.user.is_authenticated

    def has_object_permission(self, request: Request, view: object, obj: Any) -> bool:
        return has_org_staff_access(request.user, obj)
