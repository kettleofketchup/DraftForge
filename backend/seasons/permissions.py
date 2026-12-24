from django.contrib.auth.models import AnonymousUser
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotAuthenticated, PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from app.models import CustomUser
from league.models import League
from league.permissions import has_league_admin_access, has_league_staff_access


def can_manage(user: CustomUser | AnonymousUser, league: League) -> bool:
    return has_league_admin_access(user, league)


def can_staff(user: CustomUser | AnonymousUser, league: League) -> bool:
    return has_league_staff_access(user, league)


def require_manage(request: Request, league: League) -> None:
    if not request.user or not request.user.is_authenticated:
        raise NotAuthenticated
    if not can_manage(request.user, league):
        raise PermissionDenied


class IsLeagueSeasonAdmin(BasePermission):
    def has_permission(self, request: Request, view: APIView) -> bool:
        if not request.user or not request.user.is_authenticated:
            return False
        league = get_object_or_404(League, pk=view.kwargs["league_id"])
        return can_manage(request.user, league)
