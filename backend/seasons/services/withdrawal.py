from datetime import datetime

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser
from seasons.log_actions import SeasonLogAction
from seasons.models import SeasonTeam, SeasonTeamMember
from seasons.models.choices import LeftReason, MemberRole, TeamStatus
from seasons.services.lifecycle import Actor, log_season
from telemetry.logging import get_logger

log = get_logger(__name__)


def withdraw_team(
    team: SeasonTeam,
    actor: Actor,
    *,
    reason: str = "",
    now: datetime | None = None,
) -> SeasonTeam:
    now = now or timezone.now()
    with transaction.atomic():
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
            details={"previous": previous, "member_ids": member_ids},
        )
    log.info(
        "season_team_withdrawn",
        system="seasons",
        subsystem="registration",
        season_id=team.season_id,
        team_id=team.pk,
        previous=previous,
        members=len(member_ids),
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
