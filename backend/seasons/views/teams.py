from typing import Any

from django.db.models import Exists, OuterRef
from django.http import Http404
from django.utils import timezone
from rest_framework.decorators import api_view, parser_classes
from rest_framework.exceptions import (
    NotAuthenticated,
    PermissionDenied,
    ValidationError,
)
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from app.models import CustomUser
from league.models import League
from league.permissions import can_view_league_members
from org.models import OrgUser
from seasons import errors
from seasons.api_schemas import (
    DivisionAssign,
    MemberAdd,
    MemberRoleChange,
    TeamDecision,
    TeamRegistration,
    TeamRename,
)
from seasons.loaders import load_member, load_season, load_team
from seasons.models import Season, SeasonTeam
from seasons.permissions import (
    can_manage,
    can_see_org_members,
    can_staff,
    is_captain,
    registration_error,
    require_manage,
)
from seasons.selectors import LOCKED_STATUSES, roster_locked, visible_teams
from seasons.serializers.team import (
    SeasonTeamSerializer,
    build_viewer,
    with_team_rosters,
)
from seasons.serializers.users import UserSlimSerializer
from seasons.services import registration
from seasons.throttles import SeasonsMemberLookupThrottle
from seasons.views.common import parse_body
from telemetry.logging import get_logger
from user.member_search import MAX_RESULTS, name_or_steam_q
from user.querysets import with_user_profiles

log = get_logger(__name__)

QUERY_MAX = 64


def charge_lookups(request: Request, count: int) -> None:
    for _ in range(count):
        throttle = SeasonsMemberLookupThrottle()
        if not throttle.allow_request(request, None):
            raise errors.season_throttled(throttle.wait())


def record_lookup(request: Request) -> None:
    SeasonsMemberLookupThrottle().allow_request(request, None)


def _charge_cap_refusal(request: Request, league: League, exc: ValidationError) -> None:
    detail = exc.detail
    if not isinstance(detail, dict) or detail.get("code") != errors.MMR_CAP_EXCEEDED:
        return
    if can_staff(request.user, league) or not can_see_org_members(request.user, league):
        return
    record_lookup(request)


def _require_auth(request: Request) -> CustomUser:
    if not request.user or not request.user.is_authenticated:
        raise NotAuthenticated
    return request.user


def _roster_actor(request: Request, team: SeasonTeam) -> bool:
    user = _require_auth(request)
    season = team.season
    if can_manage(user, season.league):
        return True
    if not is_captain(user, team):
        raise PermissionDenied
    if roster_locked(season, timezone.now()):
        raise errors.season_denied(
            errors.ROSTER_LOCKED, "The roster is locked; ask a league admin."
        )
    return False


def team_payload(request: Request, season: Season, team_pk: int) -> dict[str, Any]:
    team = with_team_rosters(SeasonTeam.objects.filter(pk=team_pk)).get()
    team.season = season
    viewer = build_viewer(request.user, season, [team])
    return SeasonTeamSerializer(team, context={"viewer": viewer}).data


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def season_teams(request: Request, season_id: int) -> Response:
    if request.method == "GET":
        season = load_season(request, season_id)
        user_id = request.user.pk if request.user.is_authenticated else None
        teams = list(
            with_team_rosters(
                visible_teams(
                    season, user_id, staff=can_staff(request.user, season.league)
                )
            ).order_by("name", "pk")
        )
        for team in teams:
            team.season = season
        viewer = build_viewer(request.user, season, teams)
        data = SeasonTeamSerializer(teams, many=True, context={"viewer": viewer}).data
        return Response(data)

    season = load_season(request, season_id, for_write=True)
    denial = registration_error(request.user, season, timezone.now())
    if denial is not None:
        raise denial
    data = parse_body(TeamRegistration, request)
    if not can_see_org_members(request.user, season.league):
        charge_lookups(request, len(data.members))
    try:
        team = registration.register_team(season, request.user, data)
    except ValidationError as exc:
        _charge_cap_refusal(request, season.league, exc)
        raise
    return Response(team_payload(request, season, team.pk), status=201)


@api_view(["GET", "PATCH"])
@parser_classes([JSONParser])
def season_team(request: Request, season_id: int, team_id: int) -> Response:
    if request.method == "GET":
        season = load_season(request, season_id)
        user_id = request.user.pk if request.user.is_authenticated else None
        visible = visible_teams(
            season, user_id, staff=can_staff(request.user, season.league)
        )
        if not visible.filter(pk=team_id).exists():
            raise Http404
        return Response(team_payload(request, season, team_id))

    season = load_season(request, season_id, for_write=True)
    team = load_team(season, team_id)
    as_admin = _roster_actor(request, team)
    data = parse_body(TeamRename, request)
    if data.captain_user_id is not None and not as_admin:
        raise PermissionDenied
    registration.rename_team(team, request.user, data, as_admin=as_admin)
    return Response(team_payload(request, season, team.pk))


@api_view(["POST"])
@parser_classes([JSONParser])
def team_members(request: Request, season_id: int, team_id: int) -> Response:
    season = load_season(request, season_id, for_write=True)
    team = load_team(season, team_id)
    as_admin = _roster_actor(request, team)
    data = parse_body(MemberAdd, request)
    if data.override_mmr_cap and not as_admin:
        raise errors.season_denied(
            errors.MMR_OVERRIDE_FORBIDDEN, "Only league admins can override the cap."
        )
    if not can_see_org_members(request.user, season.league):
        charge_lookups(request, 1)
    try:
        registration.add_member(
            team,
            request.user,
            data,
            data.role,
            as_admin=as_admin,
            override_mmr_cap=data.override_mmr_cap,
        )
    except ValidationError as exc:
        _charge_cap_refusal(request, season.league, exc)
        raise
    return Response(team_payload(request, season, team.pk), status=201)


@api_view(["PATCH", "DELETE"])
@parser_classes([JSONParser])
def team_member(
    request: Request, season_id: int, team_id: int, user_id: int
) -> Response:
    season = load_season(request, season_id, for_write=True)
    team = load_team(season, team_id)
    member = load_member(team, user_id)
    if request.method == "PATCH":
        as_admin = _roster_actor(request, team)
        data = parse_body(MemberRoleChange, request)
        if data.override_mmr_cap and not as_admin:
            raise errors.season_denied(
                errors.MMR_OVERRIDE_FORBIDDEN,
                "Only league admins can override the cap.",
            )
        try:
            registration.change_role(
                team,
                request.user,
                member,
                data.role,
                as_admin=as_admin,
                override_mmr_cap=data.override_mmr_cap,
            )
        except ValidationError as exc:
            _charge_cap_refusal(request, season.league, exc)
            raise
        return Response(team_payload(request, season, team.pk))

    user = _require_auth(request)
    if member.user_id == user.pk and not can_manage(user, season.league):
        if season.status in LOCKED_STATUSES:
            raise errors.season_denied(
                errors.ROSTER_LOCKED, "Rosters are fixed once the season has started."
            )
        as_admin = False
    else:
        as_admin = _roster_actor(request, team)
    registration.remove_member(team, user, member, as_admin=as_admin)
    return Response(status=204)


@api_view(["POST"])
@parser_classes([JSONParser])
def team_withdraw(request: Request, season_id: int, team_id: int) -> Response:
    season = load_season(request, season_id, for_write=True)
    team = load_team(season, team_id)
    user = _require_auth(request)
    as_admin = can_manage(user, season.league)
    if not as_admin:
        if not is_captain(user, team):
            raise PermissionDenied
        if roster_locked(season, timezone.now()):
            raise errors.season_denied(
                errors.ROSTER_LOCKED,
                "The roster is locked; ask a league admin to withdraw the team.",
            )
    registration.withdraw(team, user)
    return Response(team_payload(request, season, team.pk))


@api_view(["POST"])
@parser_classes([JSONParser])
def team_decision(request: Request, season_id: int, team_id: int) -> Response:
    season = load_season(request, season_id, for_write=True)
    require_manage(request, season.league)
    team = load_team(season, team_id)
    data = parse_body(TeamDecision, request)
    registration.decide(team, request.user, data)
    return Response(team_payload(request, season, team.pk))


@api_view(["POST"])
@parser_classes([JSONParser])
def team_division(request: Request, season_id: int, team_id: int) -> Response:
    season = load_season(request, season_id, for_write=True)
    require_manage(request, season.league)
    team = load_team(season, team_id)
    data = parse_body(DivisionAssign, request)
    registration.assign_division(team, request.user, data.division_id)
    return Response(team_payload(request, season, team.pk))


@api_view(["GET"])
def eligible_users(request: Request, season_id: int) -> Response:
    season = load_season(request, season_id, for_write=True)
    user = _require_auth(request)
    league = season.league
    if not registration.caller_can_pick(user, season, timezone.now()):
        raise errors.season_denied(
            errors.NOT_LEAGUE_ELIGIBLE, "You cannot pick members for this season."
        )
    query = request.query_params.get("q", "").strip()
    if len(query) > QUERY_MAX:
        raise errors.season_error(errors.TOO_LONG, "q: the search is too long.")
    members = with_user_profiles(CustomUser.objects.all(), dota=True).filter(
        Exists(
            OrgUser.objects.active().filter(
                user=OuterRef("pk"), organization_id=league.organization_id
            )
        )
    )
    if can_see_org_members(user, league):
        mode = "search"
        found = (
            list(
                members.filter(name_or_steam_q(query, league.organization_id)).order_by(
                    "username"
                )[:MAX_RESULTS]
            )
            if query
            else []
        )
    else:
        mode = "exact"
        charge_lookups(request, 1)
        found = list(members.filter(username__iexact=query)[:1]) if query else []
    log.info(
        "season_eligible_users_lookup",
        system="seasons",
        subsystem="registration",
        season_id=season.pk,
        actor_id=user.pk,
        mode=mode,
        results=len(found),
    )
    return Response({"mode": mode, "results": _eligible_results(user, league, found)})


def _eligible_results(
    user: CustomUser, league: League, found: list[CustomUser]
) -> list[dict[str, Any]]:
    staff = can_staff(user, league)
    if not (staff or can_view_league_members(user, league)):
        mmrs: dict[int, int] = {}
        league_ids: set[int] = set()
    else:
        mmrs, league_ids = registration.member_mmrs(
            league, (u.pk for u in found), seeded=staff
        )
    return [
        {
            **UserSlimSerializer(u).data,
            "league_mmr": mmrs.get(u.pk) if staff or u.pk in league_ids else None,
        }
        for u in found
    ]
