"""Whether the fact behind a notice still holds, read fresh from the database."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from seasons.models import (
    RescheduleProposal,
    Season,
    SeasonMatch,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.models.choices import MatchStatus, ProposalStatus, TeamStatus
from seasons.notices.schemas import NoticeFacts
from seasons.services.guards import LIVE_SEASON_STATUSES
from seasons.types import ACTIVE_TEAM_STATUSES


@dataclass(frozen=True, slots=True)
class Situation:
    season: Season
    # Its captain is told, unless ``member`` or ``other_team`` is set.
    team: SeasonTeam
    match: SeasonMatch | None = None
    proposal: RescheduleProposal | None = None
    member: SeasonTeamMember | None = None
    # Set when both teams of the match are told.
    other_team: SeasonTeam | None = None
    old_time: datetime | None = None
    by_staff: bool = False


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
}


def current_situation(
    key: str, season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    """None when the fact no longer holds."""
    return _CHECKS[key](season, facts, now)
