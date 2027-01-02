"""Whether the fact behind a notice still holds, read fresh from the database."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from seasons.models import RescheduleProposal, Season, SeasonMatch, SeasonTeam
from seasons.models.choices import MatchStatus, ProposalStatus, TeamStatus
from seasons.notices.schemas import NoticeFacts
from seasons.services.guards import LIVE_SEASON_STATUSES


@dataclass(frozen=True, slots=True)
class Situation:
    season: Season
    # The team whose captain is told.
    team: SeasonTeam
    match: SeasonMatch | None = None
    proposal: RescheduleProposal | None = None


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


_CHECKS: dict[str, Check] = {
    "season.team_approved": _decided(TeamStatus.APPROVED),
    "season.team_rejected": _decided(TeamStatus.REJECTED),
    "season.result_review": _result_review,
    "season.reschedule_proposed": _reschedule_proposed,
}


def current_situation(
    key: str, season: Season, facts: NoticeFacts, now: datetime
) -> Situation | None:
    """None when the fact no longer holds."""
    return _CHECKS[key](season, facts, now)
