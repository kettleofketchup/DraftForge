"""Public entry points other apps call; season internals stay private to seasons."""

from collections import defaultdict
from collections.abc import Collection
from datetime import datetime
from typing import Any

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from seasons import types
from seasons.log_actions import SeasonLogAction
from seasons.models import (
    LeagueSeasonSettings,
    RescheduleProposal,
    Season,
    SeasonLog,
    SeasonMatch,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.models.choices import LeftReason, MemberRole, SeasonStatus
from seasons.services.lifecycle import log_season
from seasons.services.withdrawal import pass_captaincy, withdraw_team
from telemetry.logging import get_logger

log = get_logger(__name__)

TERMINAL_STATUSES: frozenset[str] = frozenset(
    {SeasonStatus.COMPLETED, SeasonStatus.CANCELLED}
)

_ATTRIBUTION_FIELDS: tuple[tuple[type[Any], str], ...] = (
    (SeasonLog, "actor"),
    (SeasonLog, "target_user"),
    (SeasonTeam, "decided_by"),
    (SeasonTeamMember, "added_by"),
    (SeasonMatch, "reported_by"),
    (SeasonMatch, "confirmed_by"),
    (RescheduleProposal, "proposed_by"),
    (RescheduleProposal, "responded_by"),
    (LeagueSeasonSettings, "updated_by"),
    (Season, "created_by"),
)


def _is_live(team: SeasonTeam) -> bool:
    return (
        team.status in types.ACTIVE_TEAM_STATUSES
        and team.season.status not in TERMINAL_STATUSES
    )


def _log_by_season(
    action: str,
    change: str,
    member_ids_by_season: dict[int, list[int]],
    team_ids_by_season: dict[int, list[int]],
) -> None:
    season_ids = {*member_ids_by_season, *team_ids_by_season}
    for season in Season.objects.filter(pk__in=season_ids):
        log_season(
            season,
            None,
            action,
            details={
                "change": change,
                "member_ids": member_ids_by_season.get(season.pk, []),
                "team_ids": team_ids_by_season.get(season.pk, []),
            },
        )


def _ids_by_season(rows: QuerySet[Any]) -> dict[int, list[int]]:
    grouped: dict[int, list[int]] = defaultdict(list)
    for pk, season_id in rows.values_list("pk", "season_id"):
        grouped[season_id].append(pk)
    return dict(grouped)


def _hand_over_captaincy(
    team: SeasonTeam, leaving_user_id: int, action: str, reason: str, now: datetime
) -> None:
    new_captain = pass_captaincy(team, leaving_user_id, reason=reason)
    if new_captain is not None:
        change = "captain_passed"
    elif team.season.status not in TERMINAL_STATUSES:
        withdraw_team(team, None, now=now)
        change = "team_withdrawn"
    else:
        return
    log_season(
        team.season,
        None,
        action,
        team=team,
        details={
            "change": change,
            "team_id": team.pk,
            "new_captain_id": new_captain.pk if new_captain else None,
        },
    )


def identity_merged(drop_user_id: int, keep_user_id: int) -> None:
    if drop_user_id == keep_user_id:
        return
    now = timezone.now()
    action = SeasonLogAction.IDENTITY_MERGED
    with transaction.atomic():
        drop_active = list(
            SeasonTeamMember.objects.filter(
                user_id=drop_user_id, active=True
            ).select_related("team__season")
        )
        keep_active = (
            {
                m.season_id: m
                for m in SeasonTeamMember.objects.filter(
                    user_id=keep_user_id, active=True
                )
            }
            if drop_active
            else {}
        )
        for row in drop_active:
            keep_row = keep_active.get(row.season_id)
            if keep_row is None:
                continue
            SeasonTeamMember.objects.filter(pk=row.pk).update(
                active=False, left_at=now, left_reason=LeftReason.MERGED
            )
            team = row.team
            log_season(
                team.season,
                None,
                action,
                team=team,
                details={
                    "change": "member_deactivated",
                    "member_id": row.pk,
                    "team_id": team.pk,
                },
            )
            if team.captain_id != drop_user_id:
                continue
            if keep_row.team_id == team.pk:
                if keep_row.role != MemberRole.PLAYER:
                    SeasonTeamMember.objects.filter(pk=keep_row.pk).update(
                        role=MemberRole.PLAYER
                    )
                    log_season(
                        team.season,
                        None,
                        SeasonLogAction.MEMBER_ROLE_CHANGED,
                        team=team,
                        details={
                            "member_id": keep_row.pk,
                            "from": MemberRole.SUBSTITUTE,
                            "to": MemberRole.PLAYER,
                            "reason": "merged",
                        },
                    )
            elif team.status in types.ACTIVE_TEAM_STATUSES:
                _hand_over_captaincy(team, drop_user_id, action, "merged", now)

        for model, field in _ATTRIBUTION_FIELDS:
            model.objects.filter(**{f"{field}_id": drop_user_id}).update(
                **{f"{field}_id": keep_user_id}
            )

        member_rows = SeasonTeamMember.objects.filter(user_id=drop_user_id)
        captain_rows = SeasonTeam.objects.filter(captain_id=drop_user_id)
        members_by_season = _ids_by_season(member_rows)
        teams_by_season = _ids_by_season(captain_rows)
        if members_by_season:
            member_rows.update(user_id=keep_user_id)
        if teams_by_season:
            captain_rows.update(captain_id=keep_user_id)
        _log_by_season(action, "repointed", members_by_season, teams_by_season)
    log.info(
        "season_identity_merged",
        system="seasons",
        subsystem="hooks",
        dropped_user_id=drop_user_id,
        kept_user_id=keep_user_id,
        deactivated=sum(1 for r in drop_active if r.season_id in keep_active),
        seasons=len({*members_by_season, *teams_by_season}),
    )


def identity_forgotten(user_id: int) -> None:
    now = timezone.now()
    action = SeasonLogAction.IDENTITY_FORGOTTEN
    with transaction.atomic():
        active_rows = list(
            SeasonTeamMember.objects.filter(
                user_id=user_id, active=True
            ).select_related("team__season")
        )
        for row in active_rows:
            SeasonTeamMember.objects.filter(pk=row.pk).update(
                active=False, left_at=now, left_reason=LeftReason.FORGOTTEN
            )
            log_season(
                row.team.season,
                None,
                action,
                team=row.team,
                details={
                    "change": "member_deactivated",
                    "member_id": row.pk,
                    "team_id": row.team_id,
                },
            )
        captained = SeasonTeam.objects.filter(captain_id=user_id).select_related(
            "season"
        )
        for team in captained:
            if _is_live(team):
                _hand_over_captaincy(team, user_id, action, "forgotten", now)

        member_rows = SeasonTeamMember.objects.filter(user_id=user_id)
        captain_rows = SeasonTeam.objects.filter(captain_id=user_id)
        members_by_season = _ids_by_season(member_rows)
        teams_by_season = _ids_by_season(captain_rows)
        if members_by_season:
            member_rows.update(user=None)
        if teams_by_season:
            captain_rows.update(captain=None)
        _log_by_season(action, "nulled", members_by_season, teams_by_season)
    log.info(
        "season_identity_forgotten",
        system="seasons",
        subsystem="hooks",
        user_id=user_id,
        deactivated=len(active_rows),
        seasons=len({*members_by_season, *teams_by_season}),
    )


def deletion_blockers(user_pks: Collection[int]) -> list[QuerySet[Any]]:
    return [
        SeasonTeamMember.objects.filter(user_id__in=user_pks),
        SeasonTeam.objects.filter(captain_id__in=user_pks),
    ]
