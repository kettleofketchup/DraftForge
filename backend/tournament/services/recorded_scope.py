from collections.abc import Callable

from django.contrib.auth.models import AnonymousUser
from django.db.models import Q

from app.models import CustomUser
from league.models import League
from org.discord_sync.access import not_departed_q
from org.models import Organization
from org.permissions import has_org_staff_access
from tournament.models import Tournament
from tournament.services.team_state_payload import owning_organization
from tournament.state_types import RecordedScope
from user.permissions import is_site_admin


def _recorded_org_staff(user: CustomUser, scope: RecordedScope) -> bool:
    if scope.organization_id is None:
        return False
    organization = (
        Organization.objects.nocache().filter(pk=scope.organization_id).first()
    )
    return organization is not None and has_org_staff_access(user, organization)


def _recorded_league_staff(user: CustomUser, scope: RecordedScope) -> bool:
    if scope.league_id is None:
        return False
    return (
        League.objects.nocache()
        .filter(pk=scope.league_id, organization_id=scope.organization_id)
        .filter(Q(admins__pk=user.pk) | Q(staff__pk=user.pk))
        .filter(not_departed_q(user.pk, "organization_id"))
        .exists()
    )


def _matching_public_display(scope: RecordedScope) -> bool:
    if scope.tournament_id is None:
        return False
    current = (
        Tournament.objects.nocache()
        .filter(pk=scope.tournament_id)
        .annotate(owner_id=owning_organization())
        .values_list("league_id", "owner_id")
        .first()
    )
    return current == (scope.league_id, scope.organization_id)


def can_manage_recorded_scope(
    user: CustomUser | AnonymousUser, scope: RecordedScope
) -> bool:
    if not user.is_authenticated:
        return False
    return (
        is_site_admin(user)
        or _recorded_org_staff(user, scope)
        or _recorded_league_staff(user, scope)
    )


def can_read_recorded_scope(
    user: CustomUser | AnonymousUser, scope: RecordedScope
) -> bool:
    return _matching_public_display(scope) or can_manage_recorded_scope(user, scope)


def recorded_scope_reader(
    user: CustomUser | AnonymousUser,
) -> Callable[[RecordedScope], bool]:
    """``can_read_recorded_scope`` memoized per distinct scope for one request."""
    seen: dict[RecordedScope, bool] = {}

    def can_read(scope: RecordedScope) -> bool:
        if scope not in seen:
            seen[scope] = can_read_recorded_scope(user, scope)
        return seen[scope]

    return can_read


def recorded_scope_manager(
    user: CustomUser | AnonymousUser,
) -> Callable[[RecordedScope], bool]:
    """``can_manage_recorded_scope`` memoized per distinct scope for one request."""
    seen: dict[RecordedScope, bool] = {}

    def can_manage(scope: RecordedScope) -> bool:
        if scope not in seen:
            seen[scope] = can_manage_recorded_scope(user, scope)
        return seen[scope]

    return can_manage
