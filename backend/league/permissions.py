"""League permission helpers."""

from collections.abc import Mapping
from typing import Any

from django.contrib.auth.models import AnonymousUser
from django.db.models import Exists, OuterRef, Q
from rest_framework import permissions, serializers
from rest_framework.request import Request

from app.models import CustomUser
from league.models import League, LeagueUser
from org.discord_sync.access import is_departed_org_member, not_departed_q
from org.permissions import (
    _payload_lists_user,
    can_view_org_members,
    has_org_admin_access,
    has_org_staff_access,
)


def has_league_admin_access(user: CustomUser | AnonymousUser, league: League) -> bool:
    """Check if user is league admin, admin of the league's org, or site admin."""
    if not user.is_authenticated:
        return False

    # Site admin (Django is_staff OR is_superuser) bypasses the cascade —
    # matches the frontend permission-hook convention so the matrix
    # contract holds end-to-end.
    if user.is_staff or user.is_superuser:
        return True

    if league.organization and has_org_admin_access(user, league.organization):
        return True

    if is_departed_org_member(user, league.organization_id):
        return False

    return league.admins.filter(pk=user.pk).exists()


def has_league_staff_access(user: CustomUser | AnonymousUser, league: League) -> bool:
    """Check if user has staff access to league."""
    if not user.is_authenticated:
        return False

    if has_league_admin_access(user, league):
        return True

    if is_departed_org_member(user, league.organization_id):
        return False

    if league.staff.filter(pk=user.pk).exists():
        return True

    if league.organization and has_org_staff_access(user, league.organization):
        return True

    return False


def league_staff_q(uid: int) -> Q:
    """League rows where `uid` is league admin or staff (no site-admin shortcut)."""
    return not_departed_q(uid, "organization_id") & (
        Exists(
            League.admins.through.objects.filter(
                league_id=OuterRef("pk"), customuser_id=uid
            )
        )
        | Exists(
            League.staff.through.objects.filter(
                league_id=OuterRef("pk"), customuser_id=uid
            )
        )
    )


def _is_league_member(user: CustomUser, league_pk: int) -> bool:
    memberships = LeagueUser.objects.nocache().filter(
        league_id=league_pk, user_id=user.pk
    )
    if not (user.is_staff or user.is_superuser):
        memberships = memberships.filter(
            Q(league__organization__owner_id=user.pk)
            | Q(league__organization__admins__pk=user.pk)
            | not_departed_q(user.pk, "league__organization_id")
        )
    return memberships.exists()


def can_view_league_members(user: CustomUser | AnonymousUser, league: League) -> bool:
    """Whoever may view the linked org's members, plus the league's own members even
    when the org list is private; league staff and members for org-less leagues."""
    if not user.is_authenticated:
        return False
    if league.organization_id is not None:
        if can_view_org_members(user, league.organization_id):
            return True
    elif has_league_staff_access(user, league):
        return True
    return _is_league_member(user, league.pk)


def can_view_league_members_from_payload(
    user: CustomUser | AnonymousUser, data: Mapping[str, Any]
) -> bool:
    """can_view_league_members for a serialized LeagueSerializer payload."""
    if not user.is_authenticated:
        return False
    if user.is_staff or user.is_superuser:
        return True
    organization = data.get("organization")
    org_pk = organization.get("pk") if isinstance(organization, Mapping) else None
    if _payload_lists_user(user, data) and not is_departed_org_member(user, org_pk):
        return True
    if isinstance(organization, Mapping) and can_view_org_members(
        user, organization["pk"]
    ):
        return True
    return _is_league_member(user, data["pk"])


def _lobby_league_error(message: str) -> serializers.ValidationError:
    return serializers.ValidationError({"lobby_steam_league_id": message})


def check_lobby_steam_league_id(
    user: CustomUser | AnonymousUser, value: int | None, target: League | None
) -> None:
    """Authorize a lobby ticket ID: the target league's own, unowned, or one
    owned by a league the user admins."""
    if value is None:
        return
    if value <= 0:
        raise _lobby_league_error("Steam league ID must be a positive integer.")
    if target is not None and target.steam_league_id == value:
        return
    owner = League.objects.filter(steam_league_id=value).nocache().first()
    if owner is not None and not has_league_admin_access(user, owner):
        raise _lobby_league_error(
            f"Steam league ID {value} belongs to '{owner.name}'. "
            "Only an admin of that league can use it."
        )


class IsLeagueAdmin(permissions.BasePermission):
    """Permission check for league admin access."""

    def has_permission(self, request: Request, view: object) -> bool:
        """Allow authenticated users to proceed to object-level check."""
        return request.user and request.user.is_authenticated

    def has_object_permission(self, request: Request, view: object, obj: Any) -> bool:
        return has_league_admin_access(request.user, obj)
