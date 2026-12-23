from datetime import datetime

from django.contrib.auth.models import AnonymousUser
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import APIException, NotAuthenticated, PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from app.models import CustomUser
from league.models import League
from league.permissions import has_league_admin_access, has_league_staff_access
from org.discord_sync.access import is_departed_org_member
from org.models import OrgUser
from org.permissions import can_view_org_members
from seasons import errors
from seasons.models import Season, SeasonTeam, SeasonTeamMember
from seasons.models.choices import SeasonStatus
from seasons.selectors import ACTIVE_TEAM_STATUSES, roster_locked

AnyUser = CustomUser | AnonymousUser


def can_manage(user: AnyUser, league: League) -> bool:
    return has_league_admin_access(user, league)


def can_staff(user: AnyUser, league: League) -> bool:
    return has_league_staff_access(user, league)


def require_manage(request: Request, league: League) -> None:
    if not request.user or not request.user.is_authenticated:
        raise NotAuthenticated
    if not can_manage(request.user, league):
        raise PermissionDenied


def is_active_org_member(user: AnyUser, league: League) -> bool:
    if not user.is_authenticated or league.organization_id is None:
        return False
    return (
        OrgUser.objects.nocache()
        .filter(user_id=user.pk, organization_id=league.organization_id, is_active=True)
        .exists()
    )


def can_see_org_members(user: AnyUser, league: League) -> bool:
    if league.organization_id is None:
        return False
    return can_manage(user, league) or can_view_org_members(
        user, league.organization_id
    )


def is_captain(user: AnyUser, team: SeasonTeam) -> bool:
    if not user.is_authenticated or team.captain_id != user.pk:
        return False
    if team.status not in ACTIVE_TEAM_STATUSES:
        return False
    return not is_departed_org_member(user, team.season.league.organization_id)


def has_active_membership(user: AnyUser, season: Season) -> bool:
    if not user.is_authenticated:
        return False
    return SeasonTeamMember.objects.filter(
        season=season, user_id=user.pk, active=True
    ).exists()


def registration_error(
    user: AnyUser, season: Season, now: datetime
) -> APIException | None:
    if not user.is_authenticated:
        return NotAuthenticated()
    league = season.league
    if not is_active_org_member(user, league):
        return errors.season_denied(
            errors.NOT_LEAGUE_ELIGIBLE, "You cannot register a team in this league."
        )
    closed = season.status != SeasonStatus.REGISTRATION_OPEN
    if not closed and not can_manage(user, league):
        closes = season.registration_closes_at
        closed = roster_locked(season, now) or (closes is not None and now >= closes)
    if closed:
        return errors.season_error(
            errors.REGISTRATION_CLOSED, "Registration is closed for this season."
        )
    if has_active_membership(user, season):
        return errors.season_error(
            errors.ALREADY_ON_TEAM, "You are already on a team this season."
        )
    return None


def can_register(user: AnyUser, season: Season, now: datetime) -> bool:
    return registration_error(user, season, now) is None


class IsLeagueSeasonAdmin(BasePermission):
    def has_permission(self, request: Request, view: APIView) -> bool:
        if not request.user or not request.user.is_authenticated:
            return False
        league = get_object_or_404(League, pk=view.kwargs["league_id"])
        return can_manage(request.user, league)
