"""Whether the fact behind a notice still holds, read fresh from the database."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from django.db.models import Q

from seasons.models import (
    Division,
    RescheduleProposal,
    Season,
    SeasonMatch,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.models.choices import (
    MatchStage,
    MatchStatus,
    ProposalStatus,
    SeasonFormat,
    SeasonStatus,
    TeamStatus,
)
from seasons.notices.schemas import NoticeFacts
from seasons.selectors import public_team_q, roster_locked
from seasons.services.guards import LIVE_SEASON_STATUSES
from seasons.services.playoffs import DECIDED, season_champions
from seasons.types import ACTIVE_TEAM_STATUSES


@dataclass(frozen=True, slots=True)
class Situation:
    season: Season
    # Its captain is told, unless ``member`` or ``other_team`` is set. None in
    # posts that are not about one team.
    team: SeasonTeam | None = None
    match: SeasonMatch | None = None
    proposal: RescheduleProposal | None = None
    member: SeasonTeamMember | None = None
    # Set when both teams of the match are told.
    other_team: SeasonTeam | None = None
    old_time: datetime | None = None
    by_staff: bool = False
    # The matches a post announces.
    matches: tuple[SeasonMatch, ...] = ()
    # The post corrects or repeats an earlier one.
    again: bool = False
    # Set when ``team`` won only this division.
    division: Division | None = None


Check = Callable[[Season, NoticeFacts, datetime], Situation | None]


def _team(season: Season, team_id: int | None) -> SeasonTeam | None:
    team = (
        SeasonTeam.objects.select_related("captain")
        .filter(pk=team_id, season_id=season.pk)
        .first()
    )
    if team is not None:
        team.season = season
    return team


def _live_match(
    season: Season, match_id: int | None, status: MatchStatus
) -> SeasonMatch | None:
    if season.status not in LIVE_SEASON_STATUSES:
        return None
    return (
        SeasonMatch.objects.select_related("team_a", "team_b")
        .filter(
            pk=match_id,
            season_id=season.pk,
            status=status,
            team_a__isnull=False,
            team_b__isnull=False,
        )
        .first()
    )


def _opponent(
    season: Season, match: SeasonMatch, team_id: int | None
) -> SeasonTeam | None:
    """The other team of the match, or None when ``team_id`` does not play in it."""
    others = {match.team_a_id: match.team_b_id, match.team_b_id: match.team_a_id}
    return _team(season, others.get(team_id))


def _decided(status: TeamStatus) -> Check:
    def check(season: Season, facts: NoticeFacts, now: datetime) -> Situation | None:
        team = _team(season, facts.team_id)
        if team is None or facts.decided_at is None:
            return None
        if team.status != status or team.decided_at != facts.decided_at:
            return None
        return Situation(season, team)

    return check


def _result_review(
    season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    match = _live_match(season, facts.match_id, MatchStatus.REPORTED)
    if match is None or facts.reported_at is None:
        return None
    if match.reported_at != facts.reported_at or match.report_response:
        return None
    team = _opponent(season, match, match.reported_by_team_id)
    return None if team is None else Situation(season, team, match)


def _reschedule_proposed(
    season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    match = _live_match(season, facts.match_id, MatchStatus.SCHEDULED)
    if match is None or match.scheduled_at is None or match.scheduled_at <= now:
        return None
    proposal = RescheduleProposal.objects.filter(
        pk=facts.proposal_id, match_id=match.pk, status=ProposalStatus.PENDING
    ).first()
    if proposal is None:
        return None
    team = _opponent(season, match, proposal.proposed_by_team_id)
    return None if team is None else Situation(season, team, match, proposal)


def _reschedule_declined(
    season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    match = _live_match(season, facts.match_id, MatchStatus.SCHEDULED)
    if match is None or match.scheduled_at != facts.scheduled_at:
        return None
    proposal = RescheduleProposal.objects.filter(
        pk=facts.proposal_id,
        match_id=match.pk,
        proposed_by_team_id__in=[match.team_a_id, match.team_b_id],
        status=ProposalStatus.DECLINED,
    ).first()
    if proposal is None:
        return None
    team = _team(season, proposal.proposed_by_team_id)
    return None if team is None else Situation(season, team, match, proposal)


def _approved_teams(
    season: Season, match: SeasonMatch
) -> tuple[SeasonTeam, SeasonTeam] | None:
    a, b = _team(season, match.team_a_id), _team(season, match.team_b_id)
    if a is None or b is None or {a.status, b.status} != {TeamStatus.APPROVED}:
        return None
    return a, b


def _match_time_changed(
    season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    match = _live_match(season, facts.match_id, MatchStatus.SCHEDULED)
    if match is None or match.scheduled_at is None or facts.old_time is None:
        return None
    if match.scheduled_at != facts.new_time or match.scheduled_at <= now:
        return None
    teams = _approved_teams(season, match)
    if teams is None:
        return None
    team, other = teams
    return Situation(
        season,
        team,
        match,
        other_team=other,
        old_time=facts.old_time,
        by_staff=bool(facts.by_staff),
    )


def _match_reminder(
    season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    match = _live_match(season, facts.match_id, MatchStatus.SCHEDULED)
    if match is None or match.scheduled_at is None or match.scheduled_at <= now:
        return None
    if (match.scheduled_at, match.team_a_id, match.team_b_id) != (
        facts.scheduled_at,
        facts.team_a_id,
        facts.team_b_id,
    ):
        return None
    teams = _approved_teams(season, match)
    if teams is None:
        return None
    return Situation(season, teams[0], match, other_team=teams[1])


def _member(season: Season, member_id: int | None) -> SeasonTeamMember | None:
    """The roster row with its team and user, or None when it has no user."""
    member = (
        SeasonTeamMember.objects.select_related("user", "team")
        .filter(pk=member_id, season_id=season.pk, user__isnull=False)
        .first()
    )
    if member is not None:
        member.team.season = season
    return member


def _roster_added(
    season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    member = _member(season, facts.member_id)
    if member is None or not member.active:
        return None
    if member.team.status not in ACTIVE_TEAM_STATUSES:
        return None
    return Situation(season, member.team, member=member)


def _roster_removed(
    season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    member = _member(season, facts.member_id)
    if member is None:
        return None
    on_team = SeasonTeamMember.objects.filter(
        team_id=member.team_id, user_id=member.user_id, active=True
    )
    return None if on_team.exists() else Situation(season, member.team, member=member)


def _registration_open(
    season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    closes = season.registration_closes_at
    if season.status != SeasonStatus.REGISTRATION_OPEN or roster_locked(season, now):
        return None
    if closes is not None and closes <= now:
        return None
    return Situation(season, again=bool(facts.reopened))


def _announced(
    season: Season, stage: MatchStage, round_n: int | None = None
) -> Situation | None:
    """Matches that will be played, between teams that may be named."""
    if season.status not in LIVE_SEASON_STATUSES:
        return None
    matches = (
        SeasonMatch.objects.select_related("team_a", "team_b")
        .filter(public_team_q("team_a__"), season_id=season.pk, stage=stage)
        .filter(Q(team_b__isnull=True) | public_team_q("team_b__"))
        .exclude(status__in=[MatchStatus.FORFEIT, MatchStatus.CANCELLED])
        .order_by("round", "division__order", "division_id", "position")
    )
    if round_n is not None:
        matches = matches.filter(round=round_n)
    found = tuple(matches)
    return Situation(season, matches=found) if found else None


def _round_posted(
    season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    # A round-robin schedule is announced as a whole.
    round_n = facts.round if season.format == SeasonFormat.SWISS else None
    return _announced(season, MatchStage.REGULAR, round_n)


def _bracket_posted(
    season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    return _announced(season, MatchStage.PLAYOFF, 1)


def _results_posted(
    season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    match = (
        SeasonMatch.objects.select_related("team_a", "team_b", "winner")
        .filter(public_team_q("team_a__"), public_team_q("team_b__"))
        .filter(pk=facts.match_id, season_id=season.pk, status__in=DECIDED)
        .first()
    )
    if match is None or (
        match.winner_id,
        match.team_a_wins,
        match.team_b_wins,
        match.status == MatchStatus.FORFEIT,
    ) != (facts.winner_id, facts.team_a_wins, facts.team_b_wins, facts.forfeit):
        return None
    return Situation(season, match=match, again=bool(facts.corrected))


def _champion_posted(
    season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    for division, champion in season_champions(season, now):
        won = (champion.pk, division.pk if division else None)
        if won == (facts.champion_id, facts.division_id):
            public = SeasonTeam.objects.filter(public_team_q(), pk=champion.pk)
            if public.exists():
                return Situation(season, champion, division=division)
    return None


_CHECKS: dict[str, Check] = {
    "season.team_approved": _decided(TeamStatus.APPROVED),
    "season.team_rejected": _decided(TeamStatus.REJECTED),
    "season.result_review": _result_review,
    "season.reschedule_proposed": _reschedule_proposed,
    "season.reschedule_declined": _reschedule_declined,
    "season.match_time_changed": _match_time_changed,
    "season.roster_added": _roster_added,
    "season.roster_removed": _roster_removed,
    "season.match_reminder": _match_reminder,
    "season.registration_open": _registration_open,
    "season.round_posted": _round_posted,
    "season.results_posted": _results_posted,
    "season.bracket_posted": _bracket_posted,
    "season.champion_posted": _champion_posted,
}


def current_situation(
    key: str, season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    """None when the fact no longer holds."""
    return _CHECKS[key](season, facts, now)
