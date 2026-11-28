"""User search API view."""

from django.db.models import Exists, OuterRef, Q
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from app.models import CustomUser
from league.models import League, LeagueUser
from org.models import Organization, OrgUser
from org.permissions import can_view_org_members, has_org_staff_access
from org.user_search import user_name_q
from telemetry.logging import get_logger
from user.querysets import with_user_profiles
from user.serializers import TournamentUserSerializer

log = get_logger(__name__)

ORG_MEMBERS_SCOPE = "org_members"
MAX_RESULTS = 20


def _name_or_steam_q(query: str, org_id: int | None) -> Q:
    q_filter = user_name_q(query, org_id=org_id)
    if query.isdigit():
        q_filter |= Q(steamid=int(query)) | Q(steam_account_id=int(query))
    return q_filter


def _parse_org(raw: str | None) -> Organization | None:
    if not raw:
        return None
    try:
        return Organization.objects.get(pk=int(raw))
    except (Organization.DoesNotExist, ValueError):
        return None


def _search_org_members(request: Request, query: str) -> Response:
    """Members of one org, for anyone who may view that org's member list."""
    org_id = request.query_params.get("org_id")
    if not org_id:
        return Response(
            {"error": "org_id is required for this scope"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    org = _parse_org(org_id)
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
        .filter(_name_or_steam_q(query, org.pk))
        .filter(Exists(OrgUser.objects.filter(user=OuterRef("pk"), organization=org)))
        .order_by("username")
    )
    return Response(TournamentUserSerializer(users_qs[:MAX_RESULTS], many=True).data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def search_users(request: Request) -> Response:
    """
    Search users by username, nickname, Discord names, or Steam ID.

    Query params:
    - q: Search query (min 2 characters)
    - org_id: Optional org ID; also matches that org's server nicknames,
      ranks its members first and annotates membership (org staff only)
    - league_id: Optional league ID for membership annotation
    - scope: "org_members" returns only members of `org_id`, without
      annotations, to anyone who may view that org's member list

    Returns max 20 results.
    """
    query = request.query_params.get("q", "").strip()

    if len(query) < 2:
        return Response(
            {"error": "Search query must be at least 2 characters"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    scope = request.query_params.get("scope")
    if scope == ORG_MEMBERS_SCOPE:
        return _search_org_members(request, query)
    if scope:
        return Response(
            {"error": "Unknown search scope"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    org = _parse_org(request.query_params.get("org_id"))

    if org and not has_org_staff_access(request.user, org):
        return Response(
            {"error": "You do not have access to this organization"},
            status=status.HTTP_403_FORBIDDEN,
        )

    q_filter = _name_or_steam_q(query, org.pk if org else None)
    users_qs = with_user_profiles(CustomUser.objects.all(), dota=True).filter(q_filter)
    if org:
        users_qs = users_qs.annotate(
            is_org_member=Exists(
                OrgUser.objects.filter(user=OuterRef("pk"), organization=org)
            )
        ).order_by("-is_org_member", "username")
    data = TournamentUserSerializer(users_qs[:MAX_RESULTS], many=True).data

    if org:
        league = None
        league_id = request.query_params.get("league_id")
        if league_id:
            try:
                league = League.objects.get(pk=int(league_id))
            except (League.DoesNotExist, ValueError):
                pass

        user_ids = [u["pk"] for u in data]

        league_member_ids = set()
        if league:
            league_member_ids = set(
                LeagueUser.objects.filter(
                    league=league, user_id__in=user_ids
                ).values_list("user_id", flat=True)
            )

        org_nicknames: dict[int, str | None] = dict(
            OrgUser.objects.filter(organization=org, user_id__in=user_ids).values_list(
                "user_id", "guild_nickname"
            )
        )
        org_member_ids = set(org_nicknames)

        other_org_map = {}
        remaining_ids = set(user_ids) - org_member_ids - league_member_ids
        if remaining_ids:
            other_memberships = (
                OrgUser.objects.filter(user_id__in=remaining_ids)
                .select_related("organization")
                .values_list("user_id", "organization__name")
            )
            for uid, org_name in other_memberships:
                if uid not in other_org_map:
                    other_org_map[uid] = org_name

        for user_data in data:
            uid = user_data["pk"]
            user_data["guildNickname"] = org_nicknames.get(uid)
            if uid in league_member_ids:
                user_data["membership"] = "league"
                user_data["membership_label"] = league.name if league else ""
            elif uid in org_member_ids:
                user_data["membership"] = "org"
                user_data["membership_label"] = org.name
            elif uid in other_org_map:
                user_data["membership"] = "other_org"
                user_data["membership_label"] = other_org_map[uid]
            else:
                user_data["membership"] = None
                user_data["membership_label"] = None

    return Response(data)
