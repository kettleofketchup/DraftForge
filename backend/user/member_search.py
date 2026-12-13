"""Shared `/api/users/search/` helpers and its `org_members` scope."""

from django.db.models import Exists, OuterRef, Q
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from app.models import CustomUser
from org.models import Organization, OrgUser
from org.permissions import can_view_org_members
from org.user_search import user_name_q
from telemetry.logging import get_logger
from user.querysets import with_user_profiles
from user.serializers import TournamentUserSerializer

log = get_logger(__name__)

ORG_MEMBERS_SCOPE = "org_members"
MAX_RESULTS = 20


def name_or_steam_q(query: str, org_id: int | None) -> Q:
    q_filter = user_name_q(query, org_id=org_id)
    if query.isdigit():
        q_filter |= Q(steamid=int(query)) | Q(steam_account_id=int(query))
    return q_filter


def parse_org(raw: str | None) -> Organization | None:
    if not raw:
        return None
    try:
        return Organization.objects.get(pk=int(raw))
    except (Organization.DoesNotExist, ValueError):
        return None


def search_org_members(request: Request, query: str) -> Response:
    """Members of one org, for anyone who may view that org's member list."""
    org_id = request.query_params.get("org_id")
    if not org_id:
        return Response(
            {"error": "org_id is required for this scope"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    org = parse_org(org_id)
    if org is None or not can_view_org_members(request.user, org):
        log.info(
            "user_search_org_members_denied",
            system="user",
            subsystem="search",
            user_id=request.user.pk,
            org_id=org.pk if org else None,
        )
        return Response(
            {"error": "You do not have access to this organization's members"},
            status=status.HTTP_403_FORBIDDEN,
        )
    users_qs = (
        with_user_profiles(CustomUser.objects.all(), dota=True)
        .filter(name_or_steam_q(query, org.pk))
        .filter(
            Exists(
                OrgUser.objects.active().filter(user=OuterRef("pk"), organization=org)
            )
        )
        .order_by("username")
    )
    return Response(TournamentUserSerializer(users_qs[:MAX_RESULTS], many=True).data)
