from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.request import Request

from league.models import League
from seasons.models import (
    Division,
    RescheduleProposal,
    Season,
    SeasonMatch,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.models.choices import SeasonStatus
from seasons.permissions import can_manage, require_manage
from seasons.selectors import seasons_enabled, with_team_count


def load_managed_league(request: Request, lid: int) -> League:
    league = get_object_or_404(League, pk=lid)
    if request.method != "GET" and not seasons_enabled(league):
        raise Http404
    require_manage(request, league)
    return league


def load_season(request: Request, sid: int, *, for_write: bool = False) -> Season:
    season = get_object_or_404(
        with_team_count(Season.objects.select_related("league")), pk=sid
    )
    if season.status == SeasonStatus.DRAFT and not can_manage(
        request.user, season.league
    ):
        raise Http404
    if for_write and not seasons_enabled(season.league):
        raise Http404
    return season


def load_division(season: Season, did: int) -> Division:
    return get_object_or_404(Division, pk=did, season_id=season.pk)


def load_team(season: Season, tid: int) -> SeasonTeam:
    team = get_object_or_404(SeasonTeam, pk=tid, season_id=season.pk)
    team.season = season
    return team


def load_member(team: SeasonTeam, uid: int) -> SeasonTeamMember:
    member = get_object_or_404(
        SeasonTeamMember.objects.select_related("user"),
        team_id=team.pk,
        user_id=uid,
        active=True,
    )
    member.team = team
    return member


def load_match(season: Season, mid: int) -> SeasonMatch:
    match = get_object_or_404(SeasonMatch, pk=mid, season_id=season.pk)
    match.season = season
    return match


def load_proposal(season: Season, mid: int, pid: int) -> RescheduleProposal:
    proposal = get_object_or_404(
        RescheduleProposal.objects.select_related("match"),
        pk=pid,
        match_id=mid,
        match__season_id=season.pk,
    )
    proposal.match.season = season
    return proposal
