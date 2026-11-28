from django.contrib.auth.models import AnonymousUser
from django.db.models import Q

from app.models import CustomUser
from league.models import League
from org.models import Organization
from org.permissions import has_org_staff_access
from tournament.models import Tournament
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
        .exists()
    )


def _matching_public_display(scope: RecordedScope) -> bool:
    if scope.tournament_id is None:
        return False
    tournament = (
        Tournament.objects.nocache()
        .select_related("league")
        .filter(pk=scope.tournament_id)
        .first()
    )
    if tournament is None:
        return False
    league = tournament.league
    return (tournament.league_id, league.organization_id if league else None) == (
        scope.league_id,
        scope.organization_id,
    )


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
