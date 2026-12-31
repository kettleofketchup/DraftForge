from django.db.models import Q
from rest_framework.decorators import api_view, parser_classes
from rest_framework.exceptions import NotAuthenticated
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from seasons import errors
from seasons.api_schemas import (
    CancelRequest,
    ReportRequest,
    ReportResponseRequest,
    RescheduleRequest,
    RescheduleRespond,
    ResultRequest,
    ScheduleGenerate,
    ScheduleSet,
)
from seasons.loaders import load_match, load_proposal, load_season
from seasons.models import RescheduleProposal, Season, SeasonMatch
from seasons.permissions import build_match_viewer, require_manage
from seasons.serializers.match import (
    RescheduleProposalSerializer,
    SeasonMatchSerializer,
    with_match_details,
)
from seasons.services import reschedule, results, schedule
from seasons.types import MATCH_STAGES
from seasons.views.common import parse_body, parse_result_body

INT_FILTERS: dict[str, str] = {
    "round": "round",
    "division": "division_id",
}


def _int_param(request: Request, name: str) -> int | None:
    raw = request.query_params.get(name)
    if raw in (None, ""):
        return None
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value < 1:
        raise errors.season_error(
            errors.INVALID_REQUEST, f"{name} must be a positive integer."
        )
    return value


@api_view(["GET"])
def season_matches(request: Request, season_id: int) -> Response:
    season = load_season(request, season_id)
    matches = SeasonMatch.objects.filter(season=season)
    stage = request.query_params.get("stage")
    if stage:
        if stage not in MATCH_STAGES:
            raise errors.season_error(errors.INVALID_REQUEST, "Unknown stage.")
        matches = matches.filter(stage=stage)
    for param, column in INT_FILTERS.items():
        value = _int_param(request, param)
        if value is not None:
            matches = matches.filter(**{column: value})
    team = _int_param(request, "team")
    if team is not None:
        matches = matches.filter(Q(team_a_id=team) | Q(team_b_id=team))
    viewer = build_match_viewer(request.user, season)
    data = SeasonMatchSerializer(
        with_match_details(matches),
        many=True,
        context={"viewer": viewer, "season": season},
    ).data
    return Response(data)


@api_view(["GET"])
def season_match(request: Request, season_id: int, match_id: int) -> Response:
    season = load_season(request, season_id)
    match = load_match(season, match_id)
    match = with_match_details(SeasonMatch.objects.filter(pk=match.pk)).get()
    viewer = build_match_viewer(request.user, season)
    return Response(
        SeasonMatchSerializer(match, context={"viewer": viewer, "season": season}).data
    )


@api_view(["POST"])
@parser_classes([JSONParser])
def schedule_generate(request: Request, season_id: int) -> Response:
    season = load_season(request, season_id, for_write=True)
    require_manage(request, season.league)
    data = parse_body(ScheduleGenerate, request)
    created = schedule.generate(season, request.user, expected_round=data.round)
    matches = with_match_details(
        SeasonMatch.objects.filter(pk__in=[m.pk for m in created])
    )
    viewer = build_match_viewer(request.user, season)
    payload = SeasonMatchSerializer(
        matches, many=True, context={"viewer": viewer, "season": season}
    ).data
    return Response(payload, status=201)


def _match_response(request: Request, season: Season, match: SeasonMatch) -> Response:
    fresh = with_match_details(SeasonMatch.objects.filter(pk=match.pk)).get()
    viewer = build_match_viewer(request.user, season)
    return Response(
        SeasonMatchSerializer(fresh, context={"viewer": viewer, "season": season}).data
    )


def _require_auth(request: Request) -> None:
    if not request.user or not request.user.is_authenticated:
        raise NotAuthenticated


def _write_target(request: Request, season_id: int, match_id: int) -> SeasonMatch:
    season = load_season(request, season_id, for_write=True)
    match = load_match(season, match_id)
    _require_auth(request)
    return match


def _proposal_target(
    request: Request, season_id: int, match_id: int, proposal_id: int
) -> RescheduleProposal:
    season = load_season(request, season_id, for_write=True)
    proposal = load_proposal(season, match_id, proposal_id)
    _require_auth(request)
    return proposal


def _proposal_response(proposal: RescheduleProposal, status: int = 200) -> Response:
    proposal.refresh_from_db()
    return Response(RescheduleProposalSerializer(proposal).data, status=status)


@api_view(["POST"])
@parser_classes([JSONParser])
def match_report(request: Request, season_id: int, match_id: int) -> Response:
    match = _write_target(request, season_id, match_id)
    data = parse_result_body(ReportRequest, request)
    done = results.report(match, request.user, data.games)
    return _match_response(request, match.season, done)


@api_view(["POST"])
@parser_classes([JSONParser])
def match_report_respond(request: Request, season_id: int, match_id: int) -> Response:
    match = _write_target(request, season_id, match_id)
    data = parse_body(ReportResponseRequest, request)
    done = results.respond_report(match, request.user, data.agree, data.reason)
    return _match_response(request, match.season, done)


@api_view(["POST"])
@parser_classes([JSONParser])
def match_confirm(request: Request, season_id: int, match_id: int) -> Response:
    match = _write_target(request, season_id, match_id)
    done = results.confirm(match, request.user)
    return _match_response(request, match.season, done)


@api_view(["POST"])
@parser_classes([JSONParser])
def match_reject_report(request: Request, season_id: int, match_id: int) -> Response:
    match = _write_target(request, season_id, match_id)
    done = results.reject_report(match, request.user)
    return _match_response(request, match.season, done)


@api_view(["POST"])
@parser_classes([JSONParser])
def match_result(request: Request, season_id: int, match_id: int) -> Response:
    match = _write_target(request, season_id, match_id)
    data = parse_result_body(ResultRequest, request)
    done = results.enter_result(match, request.user, data)
    return _match_response(request, match.season, done)


@api_view(["POST"])
@parser_classes([JSONParser])
def match_cancel(request: Request, season_id: int, match_id: int) -> Response:
    match = _write_target(request, season_id, match_id)
    data = parse_body(CancelRequest, request)
    done = results.cancel_match(match, request.user, data.reason)
    return _match_response(request, match.season, done)


@api_view(["PUT"])
@parser_classes([JSONParser])
def match_schedule(request: Request, season_id: int, match_id: int) -> Response:
    match = _write_target(request, season_id, match_id)
    data = parse_body(ScheduleSet, request)
    done = reschedule.staff_set_time(match, request.user, data.scheduled_at)
    return _match_response(request, match.season, done)


@api_view(["POST"])
@parser_classes([JSONParser])
def match_reschedule(request: Request, season_id: int, match_id: int) -> Response:
    match = _write_target(request, season_id, match_id)
    data = parse_body(RescheduleRequest, request)
    proposal = reschedule.propose(match, request.user, data.proposed_at)
    return _proposal_response(proposal, status=201)


@api_view(["POST"])
@parser_classes([JSONParser])
def reschedule_respond(
    request: Request, season_id: int, match_id: int, proposal_id: int
) -> Response:
    proposal = _proposal_target(request, season_id, match_id, proposal_id)
    data = parse_body(RescheduleRespond, request)
    done = reschedule.respond(proposal, request.user, data.accept)
    return _proposal_response(done)


@api_view(["POST"])
@parser_classes([JSONParser])
def reschedule_withdraw(
    request: Request, season_id: int, match_id: int, proposal_id: int
) -> Response:
    proposal = _proposal_target(request, season_id, match_id, proposal_id)
    done = reschedule.withdraw(proposal, request.user)
    return _proposal_response(done)
