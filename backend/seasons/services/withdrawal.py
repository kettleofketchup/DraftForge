from datetime import datetime
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from app.models import CustomUser
from seasons.engine.standings import sweep_wins
from seasons.log_actions import SeasonLogAction
from seasons.models import SeasonMatch, SeasonTeam, SeasonTeamMember
from seasons.models.choices import (
    LeftReason,
    MatchStage,
    MatchStatus,
    MemberRole,
    TeamStatus,
)
from seasons.services.audit import Actor, log_season
from seasons.services.reschedule import supersede_pending_for
from seasons.services.rounds import division_current_round
from telemetry.logging import get_logger

log = get_logger(__name__)

FORFEIT_FIELDS: list[str] = [
    "status",
    "forfeit_by",
    "double_forfeit",
    "winner",
    "team_a_wins",
    "team_b_wins",
    "reported_games",
    "reported_by_team",
    "report_response",
    "report_dispute_reason",
]


def clear_report(match: SeasonMatch) -> None:
    match.reported_games = None
    match.reported_by_team = None
    match.report_response = ""
    match.report_dispute_reason = ""


def apply_forfeit(match: SeasonMatch, team: SeasonTeam, *, save: bool = True) -> None:
    sweep = sweep_wins(match.best_of)
    team_is_a = match.team_a_id == team.pk
    match.status = MatchStatus.FORFEIT
    match.forfeit_by = team
    match.double_forfeit = False
    match.winner_id = match.team_b_id if team_is_a else match.team_a_id
    match.team_a_wins = 0 if team_is_a else sweep
    match.team_b_wins = sweep if team_is_a else 0
    clear_report(match)
    if save:
        match.save(update_fields=FORFEIT_FIELDS)


def _withdraw_matches(team: SeasonTeam, now: datetime) -> dict[str, Any]:
    if team.division_id is None:
        return {}
    division = team.division
    current = division_current_round(team.season, division, now)
    regular = SeasonMatch.objects.filter(
        season_id=team.season_id, stage=MatchStage.REGULAR
    )
    scheduled = list(
        regular.filter(status=MatchStatus.SCHEDULED, team_b__isnull=False).filter(
            Q(team_a=team) | Q(team_b=team)
        )
    )
    for match in scheduled:
        apply_forfeit(match, team)
    forfeited = [m.pk for m in scheduled]
    supersede_pending_for(forfeited)
    byes = regular.filter(
        team_a=team,
        team_b__isnull=True,
        status=MatchStatus.COMPLETED,
        round__gt=current,
    )
    cancelled = list(byes.values_list("pk", flat=True))
    byes.update(status=MatchStatus.CANCELLED)
    if not forfeited and not cancelled:
        return {}
    return {
        "current_round": current,
        "forfeited_match_ids": forfeited,
        "cancelled_bye_ids": cancelled,
    }


def withdraw_team(
    team: SeasonTeam,
    actor: Actor,
    *,
    reason: str = "",
    now: datetime | None = None,
) -> SeasonTeam:
    now = now or timezone.now()
    with transaction.atomic():
        matches = _withdraw_matches(team, now)
        members = SeasonTeamMember.objects.filter(team=team, active=True)
        member_ids = list(members.values_list("pk", flat=True))
        members.update(active=False, left_at=now, left_reason=LeftReason.TEAM_WITHDRAWN)
        previous = team.status
        team.status = TeamStatus.WITHDRAWN
        team.withdrawn_at = now
        fields = ["status", "withdrawn_at"]
        if reason:
            team.status_reason = reason
            fields.append("status_reason")
        team.save(update_fields=fields)
        log_season(
            team.season,
            actor,
            SeasonLogAction.TEAM_WITHDRAWN,
            team=team,
            details={"previous": previous, "member_ids": member_ids, **matches},
        )
    log.info(
        "season_team_withdrawn",
        system="seasons",
        subsystem="registration",
        season_id=team.season_id,
        team_id=team.pk,
        previous=previous,
        members=len(member_ids),
        forfeited=len(matches.get("forfeited_match_ids", [])),
        cancelled_byes=len(matches.get("cancelled_bye_ids", [])),
        actor_id=actor.pk if actor else None,
    )
    return team


def pass_captaincy(
    team: SeasonTeam,
    leaving_user_id: int,
    *,
    actor: Actor = None,
    reason: str = "",
) -> CustomUser | None:
    with transaction.atomic():
        remaining = list(
            SeasonTeamMember.objects.filter(team=team, active=True)
            .exclude(user_id=leaving_user_id)
            .select_related("user")
            .order_by("added_at", "pk")
        )
        if not remaining:
            return None
        pick = next((m for m in remaining if m.role == MemberRole.PLAYER), None)
        if pick is None:
            pick = remaining[0]
            SeasonTeamMember.objects.filter(pk=pick.pk).update(role=MemberRole.PLAYER)
            log_season(
                team.season,
                actor,
                SeasonLogAction.MEMBER_ROLE_CHANGED,
                team=team,
                user=pick.user,
                details={
                    "member_id": pick.pk,
                    "from": MemberRole.SUBSTITUTE,
                    "to": MemberRole.PLAYER,
                    "reason": reason,
                },
            )
        team.captain = pick.user
        team.save(update_fields=["captain"])
        log_season(
            team.season,
            actor,
            SeasonLogAction.CAPTAIN_TRANSFERRED,
            team=team,
            user=pick.user,
            details={"member_id": pick.pk, "reason": reason},
        )
    log.info(
        "season_captaincy_passed",
        system="seasons",
        subsystem="registration",
        season_id=team.season_id,
        team_id=team.pk,
        new_captain_id=pick.user_id,
        reason=reason,
    )
    return pick.user
