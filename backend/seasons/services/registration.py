from collections.abc import Iterable
from datetime import datetime

from django.db import IntegrityError, transaction
from django.db.models.functions import Lower
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from app.models import CustomUser
from league.mmr_sync import league_mmr_seeds
from league.models import League, LeagueUser
from league.permissions import can_view_league_members
from org.mmr import LEAGUE_GAME, org_mmr_map
from org.models import OrgUser
from seasons import errors
from seasons.api_schemas import MemberRef, TeamDecision, TeamRegistration, TeamRename
from seasons.log_actions import SeasonLogAction
from seasons.models import (
    Division,
    Season,
    SeasonLog,
    SeasonMatch,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.models.choices import LeftReason, MemberRole, SeasonStatus, TeamStatus
from seasons.notices.emit import NoticeItem, emit, emit_many, stamp
from seasons.notices.schemas import NoticeFacts
from seasons.permissions import (
    AnyUser,
    can_manage,
    can_see_org_members,
    can_staff,
    is_active_org_member,
    registration_error,
)
from seasons.selectors import (
    ACTIVE_TEAM_STATUSES,
    LOCKED_STATUSES,
    TERMINAL_STATUSES,
    roster_locked,
)
from seasons.services.lifecycle import Actor, log_season
from seasons.services.mmr_caps import (
    CapViolation,
    MmrCapRefused,
    RosterChange,
    RosterEntry,
    change_violations,
    effective_caps,
    find_violations,
)
from seasons.services.withdrawal import withdraw_team
from seasons.types import SeasonMessageKeyLiteral
from telemetry.logging import get_logger

log = get_logger(__name__)

DECIDABLE_STATUSES: frozenset[str] = frozenset(
    {SeasonStatus.REGISTRATION_OPEN, SeasonStatus.REGISTRATION_CLOSED}
)
ROSTER_CHANGED = "roster changed"
TEAM_RENAMED = "team renamed"
NAME_CONSTRAINT = "seasons_team_active_name_uniq"


def _actor_id(actor: Actor) -> int | None:
    return actor.pk if actor is not None else None


def _lock_season(season: Season) -> Season:
    return Season.objects.select_for_update().select_related("league").get(pk=season.pk)


def _lock_team(team: SeasonTeam, season: Season) -> SeasonTeam:
    locked = SeasonTeam.objects.select_for_update().get(pk=team.pk)
    locked.season = season
    return locked


def _not_eligible() -> ValidationError:
    return errors.season_error(
        errors.MEMBER_NOT_ELIGIBLE, "That user cannot be added to this team."
    )


def _already_on_team() -> ValidationError:
    return errors.season_error(
        errors.ALREADY_ON_TEAM, "That user is already on a team this season."
    )


def _name_taken() -> ValidationError:
    return errors.season_error(
        errors.TEAM_NAME_TAKEN, "Another team this season already uses that name."
    )


def _integrity_error(exc: IntegrityError) -> ValidationError:
    if NAME_CONSTRAINT in str(exc):
        return _name_taken()
    return _already_on_team()


def caller_can_pick(user: AnyUser, season: Season, now: datetime) -> bool:
    league = season.league
    if league.organization_id is None or not user.is_authenticated:
        return False
    if can_manage(user, league):
        return True
    if not is_active_org_member(user, league) or roster_locked(season, now):
        return False
    if season.status == SeasonStatus.REGISTRATION_OPEN:
        return True
    return SeasonTeam.objects.filter(
        season=season, captain_id=user.pk, status__in=ACTIVE_TEAM_STATUSES
    ).exists()


def resolve_member(
    season: Season, actor: AnyUser, ref: MemberRef, *, full_refs: bool
) -> CustomUser:
    league = season.league
    user: CustomUser | None = None
    if league.organization_id is not None and (ref.user_id is None or full_refs):
        candidates = CustomUser.objects.nocache().filter(
            org_memberships__organization_id=league.organization_id,
            org_memberships__is_active=True,
        )
        if ref.user_id is not None:
            user = candidates.filter(pk=ref.user_id).first()
        else:
            user = candidates.filter(username__iexact=ref.discord_username).first()
    if user is None:
        log.info(
            "member_not_eligible",
            system="seasons",
            subsystem="registration",
            season_id=season.pk,
            actor_id=actor.pk if actor.is_authenticated else None,
            ref_kind="user_id" if ref.user_id is not None else "discord_username",
        )
        raise _not_eligible()
    return user


def _check_free(season: Season, user: CustomUser) -> None:
    if SeasonTeamMember.objects.filter(season=season, user=user, active=True).exists():
        raise _already_on_team()


def _check_name_free(season: Season, name: str, exclude_pk: int | None = None) -> None:
    taken = SeasonTeam.objects.annotate(lower=Lower("name")).filter(
        season=season, lower=name.lower(), status__in=ACTIVE_TEAM_STATUSES
    )
    if exclude_pk is not None:
        taken = taken.exclude(pk=exclude_pk)
    if taken.exists():
        raise _name_taken()


def _active_members(team: SeasonTeam) -> list[SeasonTeamMember]:
    return list(
        SeasonTeamMember.objects.filter(team=team, active=True).order_by(
            "added_at", "pk"
        )
    )


def _check_roster_max(season: Season, count: int) -> None:
    if count > season.roster_max:
        raise errors.season_error(
            errors.ROSTER_SIZE, "The roster would exceed the maximum size."
        )


def member_mmrs(
    league: League, user_ids: Iterable[int], *, seeded: bool
) -> tuple[dict[int, int], set[int]]:
    ids = set(user_ids)
    if not ids:
        return {}, set()
    league_rows = dict(
        LeagueUser.objects.nocache()
        .filter(league=league, user_id__in=ids)
        .values_list("user_id", "mmr")
    )
    mmrs = dict(league_rows)
    if seeded and league.organization_id is not None:
        missing = ids - set(league_rows)
        mmrs.update(
            league_mmr_seeds(org_mmr_map(league.organization_id, missing, LEAGUE_GAME))
        )
    return mmrs, set(league_rows)


def _roster_entries(team: SeasonTeam) -> list[RosterEntry]:
    return [
        RosterEntry(user_id=user_id, role=role)
        for user_id, role in SeasonTeamMember.objects.filter(
            team=team, active=True, user__isnull=False
        ).values_list("user_id", "role")
    ]


def _violation_details(violations: list[CapViolation]) -> list[dict[str, object]]:
    return [
        {
            "cap_kind": v.kind,
            "limit": v.limit,
            "actual": v.actual,
            "member_user_id": v.member_user_id,
        }
        for v in violations
    ]


def _reveal_actual(
    actor: Actor, league: League, violation: CapViolation, league_member_ids: set[int]
) -> bool:
    if actor is None:
        return False
    if can_staff(actor, league):
        return True
    return can_view_league_members(actor, league) and (
        violation.input_user_ids <= league_member_ids
    )


def _check_caps(
    team: SeasonTeam,
    actor: Actor,
    *,
    override: bool,
    change: RosterChange | None = None,
    division: Division | None = None,
) -> None:
    caps = effective_caps(team, division)
    if caps.team_total is None and caps.player_max is None:
        return
    entries = _roster_entries(team)
    before = change.before if change is not None else ()
    mmrs, league_member_ids = member_mmrs(
        team.season.league, {e.user_id for e in (*entries, *before)}, seeded=True
    )
    violations = (
        change_violations(
            caps, before, entries, change.changed_user_id, change.kind, mmrs
        )
        if change is not None
        else find_violations(caps, entries, mmrs)
    )
    if not violations:
        return
    if not override:
        raise MmrCapRefused(violations, frozenset(league_member_ids))
    details = _violation_details(violations)
    log_season(
        team.season,
        actor,
        SeasonLogAction.TEAM_DECISION,
        team=team,
        details={"override_mmr_cap": True, "violations": details},
    )
    log.info(
        "season_mmr_cap_overridden",
        system="seasons",
        subsystem="registration",
        season_id=team.season_id,
        team_id=team.pk,
        actor_id=_actor_id(actor),
        violations=details,
    )


def _record_refusal(
    season: Season,
    actor: Actor,
    refusal: MmrCapRefused,
    *,
    team: SeasonTeam | None,
    team_name: str,
    user_ids: list[int],
) -> ValidationError:
    violation = refusal.violations[0]
    SeasonLog.objects.create(
        season=season,
        actor=actor,
        action=SeasonLogAction.MMR_CAP_REFUSED,
        target_team=team,
        target_user_id=violation.member_user_id,
        details={
            "cap_kind": violation.kind,
            "team_name": team_name,
            "user_ids": user_ids,
        },
    )
    log.info(
        "season_mmr_cap_refused",
        system="seasons",
        subsystem="registration",
        season_id=season.pk,
        team_id=team.pk if team is not None else None,
        actor_id=_actor_id(actor),
        cap_kind=violation.kind,
        limit=violation.limit,
        actual=violation.actual,
        member_user_id=violation.member_user_id,
    )
    reveal = _reveal_actual(
        actor, season.league, violation, set(refusal.league_member_ids)
    )
    return errors.mmr_cap_error(violation, reveal=reveal)


def _ensure_league_users(league: League, users: list[CustomUser]) -> list[int]:
    if league.organization_id is None or not users:
        return []
    ids = {user.pk for user in users}
    existing = set(
        LeagueUser.objects.nocache()
        .filter(league=league, user_id__in=ids)
        .values_list("user_id", flat=True)
    )
    missing = ids - existing
    if not missing:
        return []
    seeds = league_mmr_seeds(org_mmr_map(league.organization_id, missing, LEAGUE_GAME))
    org_users = {
        ou.user_id: ou
        for ou in OrgUser.objects.nocache().filter(
            organization_id=league.organization_id, user_id__in=missing
        )
    }
    created: list[int] = []
    for uid in sorted(missing):
        _, made = LeagueUser.objects.get_or_create(
            user_id=uid,
            league=league,
            defaults={"org_user": org_users[uid], "mmr": seeds.get(uid, 0)},
        )
        if made:
            created.append(uid)
    if created:
        log.info(
            "season_league_users_created",
            system="seasons",
            subsystem="registration",
            league_id=league.pk,
            user_ids=created,
        )
    return created


def _back_to_pending(team: SeasonTeam, reason: str) -> bool:
    if team.status != TeamStatus.APPROVED:
        return False
    team.status = TeamStatus.PENDING
    team.status_reason = reason
    team.save(update_fields=["status", "status_reason"])
    return True


def _deactivate(
    members: Iterable[SeasonTeamMember], reason: str, now: datetime
) -> list[int]:
    ids = [member.pk for member in members]
    SeasonTeamMember.objects.filter(pk__in=ids).update(
        active=False, left_at=now, left_reason=reason
    )
    return ids


def _roster_item(
    key: SeasonMessageKeyLiteral,
    member: SeasonTeamMember,
    actor: CustomUser,
    *,
    as_admin: bool,
) -> NoticeItem:
    return NoticeItem(
        key=key,
        unique=str(member.pk),
        facts=NoticeFacts(member_id=member.pk, actor_id=actor.pk, as_admin=as_admin),
    )


def register_team(
    season: Season,
    actor: CustomUser,
    data: TeamRegistration,
    *,
    now: datetime | None = None,
) -> SeasonTeam:
    now = now or timezone.now()
    full_refs = can_see_org_members(actor, season.league)
    roster: list[tuple[CustomUser, str]] = [(actor, MemberRole.PLAYER)]
    try:
        with transaction.atomic():
            season = _lock_season(season)
            denial = registration_error(actor, season, now)
            if denial is not None:
                raise denial
            seen = {actor.pk}
            for ref in data.members:
                user = resolve_member(season, actor, ref, full_refs=full_refs)
                if user.pk in seen:
                    continue
                _check_free(season, user)
                seen.add(user.pk)
                roster.append((user, ref.role))
            _check_roster_max(season, len(roster))
            _check_name_free(season, data.name)
            try:
                with transaction.atomic():
                    team = SeasonTeam.objects.create(
                        season=season,
                        name=data.name,
                        captain=actor,
                        status=TeamStatus.PENDING,
                    )
                    members = [
                        SeasonTeamMember.objects.create(
                            team=team, user=user, role=role, added_by=actor
                        )
                        for user, role in roster
                    ]
            except IntegrityError as exc:
                raise _integrity_error(exc) from exc
            _check_caps(team, actor, override=False)
            log_season(
                season,
                actor,
                SeasonLogAction.TEAM_REGISTERED,
                team=team,
                details={"user_ids": [user.pk for user, _ in roster]},
            )
            emit_many(
                season,
                [
                    _roster_item("season.roster_added", member, actor, as_admin=False)
                    for member in members
                    if member.user_id != actor.pk
                ],
            )
    except MmrCapRefused as refusal:
        raise _record_refusal(
            season,
            actor,
            refusal,
            team=None,
            team_name=data.name,
            user_ids=[user.pk for user, _ in roster],
        ) from None
    log.info(
        "season_team_registered",
        system="seasons",
        subsystem="registration",
        season_id=season.pk,
        team_id=team.pk,
        members=len(roster),
        actor_id=actor.pk,
    )
    return team


def _require_active_team(team: SeasonTeam) -> None:
    if team.status not in ACTIVE_TEAM_STATUSES:
        raise errors.season_error(
            errors.TEAM_CLOSED, "This team is no longer pending or approved."
        )


def add_member(
    team: SeasonTeam,
    actor: CustomUser,
    ref: MemberRef,
    role: str,
    *,
    as_admin: bool,
    override_mmr_cap: bool = False,
) -> SeasonTeamMember:
    full_refs = can_see_org_members(actor, team.season.league)
    season = team.season
    try:
        with transaction.atomic():
            season = _lock_season(team.season)
            team = _lock_team(team, season)
            _require_active_team(team)
            user = resolve_member(season, actor, ref, full_refs=full_refs)
            _check_free(season, user)
            _check_roster_max(season, len(_active_members(team)) + 1)
            before = tuple(_roster_entries(team))
            try:
                with transaction.atomic():
                    member = SeasonTeamMember.objects.create(
                        team=team, user=user, role=role, added_by=actor
                    )
            except IntegrityError as exc:
                raise _integrity_error(exc) from exc
            log_season(
                season,
                actor,
                SeasonLogAction.MEMBER_ADDED,
                team=team,
                user=user,
                details={"member_id": member.pk, "role": role},
            )
            _check_caps(
                team,
                actor,
                override=as_admin and override_mmr_cap,
                change=RosterChange(before=before, changed_user_id=user.pk, kind="add"),
            )
            if as_admin:
                if team.status == TeamStatus.APPROVED:
                    _ensure_league_users(season.league, [user])
            else:
                _back_to_pending(team, ROSTER_CHANGED)
            emit(
                season,
                _roster_item("season.roster_added", member, actor, as_admin=as_admin),
            )
    except MmrCapRefused as refusal:
        raise _record_refusal(
            season, actor, refusal, team=team, team_name=team.name, user_ids=[user.pk]
        ) from None
    log.info(
        "season_member_added",
        system="seasons",
        subsystem="registration",
        season_id=season.pk,
        team_id=team.pk,
        user_id=user.pk,
        as_admin=as_admin,
        actor_id=actor.pk,
    )
    return member


def remove_member(
    team: SeasonTeam,
    actor: CustomUser,
    member: SeasonTeamMember,
    *,
    as_admin: bool,
    now: datetime | None = None,
) -> None:
    now = now or timezone.now()
    reason = LeftReason.SELF_LEFT if member.user_id == actor.pk else LeftReason.REMOVED
    with transaction.atomic():
        season = _lock_season(team.season)
        team = _lock_team(team, season)
        if member.user_id == team.captain_id:
            raise errors.season_error(
                errors.CAPTAIN_CANNOT_LEAVE,
                "The captain cannot leave; an admin must transfer captaincy first.",
            )
        _deactivate([member], reason, now)
        log_season(
            season,
            actor,
            SeasonLogAction.MEMBER_LEFT
            if reason == LeftReason.SELF_LEFT
            else SeasonLogAction.MEMBER_REMOVED,
            team=team,
            user=member.user,
            details={"member_id": member.pk, "reason": reason},
        )
        if not as_admin:
            _back_to_pending(team, ROSTER_CHANGED)
        if reason == LeftReason.REMOVED:
            emit(
                season,
                _roster_item("season.roster_removed", member, actor, as_admin=as_admin),
            )
    log.info(
        "season_member_removed",
        system="seasons",
        subsystem="registration",
        season_id=season.pk,
        team_id=team.pk,
        user_id=member.user_id,
        reason=reason,
        actor_id=actor.pk,
    )


def change_role(
    team: SeasonTeam,
    actor: CustomUser,
    member: SeasonTeamMember,
    role: str,
    *,
    as_admin: bool,
    override_mmr_cap: bool = False,
) -> SeasonTeamMember:
    if member.role == role:
        return member
    if member.user_id == team.captain_id and role != MemberRole.PLAYER:
        raise errors.season_error(
            errors.CAPTAIN_MUST_PLAY, "The captain must be a player."
        )
    season = team.season
    previous = member.role
    try:
        with transaction.atomic():
            season = _lock_season(team.season)
            team = _lock_team(team, season)
            before = tuple(_roster_entries(team))
            member.role = role
            member.save(update_fields=["role"])
            log_season(
                season,
                actor,
                SeasonLogAction.MEMBER_ROLE_CHANGED,
                team=team,
                user=member.user,
                details={"member_id": member.pk, "from": previous, "to": role},
            )
            if role == MemberRole.PLAYER:
                _check_caps(
                    team,
                    actor,
                    override=as_admin and override_mmr_cap,
                    change=RosterChange(
                        before=before, changed_user_id=member.user_id, kind="role"
                    ),
                )
            if not as_admin:
                _back_to_pending(team, ROSTER_CHANGED)
    except MmrCapRefused as refusal:
        member.role = previous
        raise _record_refusal(
            season,
            actor,
            refusal,
            team=team,
            team_name=team.name,
            user_ids=[member.user_id],
        ) from None
    return member


def rename_team(
    team: SeasonTeam, actor: CustomUser, data: TeamRename, *, as_admin: bool
) -> SeasonTeam:
    season = team.season
    original_name = team.name
    try:
        with transaction.atomic():
            season = _lock_season(team.season)
            team = _lock_team(team, season)
            _require_active_team(team)
            if data.name is not None and data.name != team.name:
                _check_name_free(season, data.name, exclude_pk=team.pk)
                previous = team.name
                team.name = data.name
                try:
                    with transaction.atomic():
                        team.save(update_fields=["name"])
                except IntegrityError as exc:
                    raise _integrity_error(exc) from exc
                log_season(
                    season,
                    actor,
                    SeasonLogAction.TEAM_RENAMED,
                    team=team,
                    details={"from": previous, "to": team.name},
                )
                if not as_admin:
                    _back_to_pending(team, TEAM_RENAMED)
            if (
                data.captain_user_id is not None
                and data.captain_user_id != team.captain_id
            ):
                _transfer_captain(team, actor, data.captain_user_id)
    except MmrCapRefused as refusal:
        raise _record_refusal(
            season,
            actor,
            refusal,
            team=team,
            team_name=original_name,
            user_ids=[data.captain_user_id] if data.captain_user_id is not None else [],
        ) from None
    return team


def _transfer_captain(team: SeasonTeam, actor: Actor, user_id: int) -> None:
    member = (
        SeasonTeamMember.objects.select_related("user")
        .filter(team=team, user_id=user_id, active=True)
        .first()
    )
    if member is None:
        raise _not_eligible()
    if member.role != MemberRole.PLAYER:
        before = tuple(_roster_entries(team))
        member.role = MemberRole.PLAYER
        member.save(update_fields=["role"])
        log_season(
            team.season,
            actor,
            SeasonLogAction.MEMBER_ROLE_CHANGED,
            team=team,
            user=member.user,
            details={
                "member_id": member.pk,
                "from": MemberRole.SUBSTITUTE,
                "to": MemberRole.PLAYER,
            },
        )
        _check_caps(
            team,
            actor,
            override=False,
            change=RosterChange(before=before, changed_user_id=user_id, kind="role"),
        )
    previous = team.captain_id
    team.captain = member.user
    team.save(update_fields=["captain"])
    log_season(
        team.season,
        actor,
        SeasonLogAction.CAPTAIN_TRANSFERRED,
        team=team,
        user=member.user,
        details={"from": previous, "to": user_id},
    )


def _season_division(season: Season, division_id: int) -> Division:
    division = Division.objects.filter(pk=division_id, season=season).first()
    if division is None:
        raise errors.season_error(
            errors.INVALID_DIVISION, "That division is not part of this season."
        )
    return division


def decide(
    team: SeasonTeam,
    actor: CustomUser,
    data: TeamDecision,
    *,
    now: datetime | None = None,
) -> SeasonTeam:
    now = now or timezone.now()
    season = team.season
    members: list[SeasonTeamMember] = []
    try:
        with transaction.atomic():
            season = _lock_season(team.season)
            team = _lock_team(team, season)
            if team.status != TeamStatus.PENDING:
                raise errors.season_error(
                    errors.TEAM_NOT_PENDING, "Only pending teams can be decided."
                )
            division = (
                _season_division(season, data.division_id)
                if data.division_id is not None
                else None
            )
            members = _active_members(team)
            if data.status == TeamStatus.REJECTED:
                _deactivate(members, LeftReason.TEAM_REJECTED, now)
                team.status = TeamStatus.REJECTED
            else:
                _check_approvable(season, team, members)
                chosen = (
                    division or team.division or season.divisions.get(is_default=True)
                )
                _check_caps(
                    team, actor, override=data.override_mmr_cap, division=chosen
                )
                team.division = chosen
                users = list(
                    CustomUser.objects.filter(pk__in=[m.user_id for m in members])
                )
                _ensure_league_users(season.league, users)
                team.status = TeamStatus.APPROVED
                team.approved_at = team.approved_at or now
            team.status_reason = data.reason
            team.decided_at = now
            team.decided_by = actor
            team.save()
            log_season(
                season,
                actor,
                SeasonLogAction.TEAM_DECISION,
                team=team,
                details={
                    "status": team.status,
                    "division_id": team.division_id,
                    "member_ids": [m.pk for m in members],
                },
            )
            emit(
                season,
                NoticeItem(
                    key=(
                        "season.team_approved"
                        if team.status == TeamStatus.APPROVED
                        else "season.team_rejected"
                    ),
                    unique=f"{team.pk}:{stamp(now)}",
                    facts=NoticeFacts(
                        team_id=team.pk, actor_id=actor.pk, decided_at=now
                    ),
                ),
            )
    except MmrCapRefused as refusal:
        raise _record_refusal(
            season,
            actor,
            refusal,
            team=team,
            team_name=team.name,
            user_ids=[m.user_id for m in members if m.user_id is not None],
        ) from None
    log.info(
        "season_team_decided",
        system="seasons",
        subsystem="registration",
        season_id=season.pk,
        team_id=team.pk,
        status=team.status,
        actor_id=actor.pk,
    )
    return team


def _check_approvable(
    season: Season, team: SeasonTeam, members: list[SeasonTeamMember]
) -> None:
    if season.league.organization_id is None:
        raise errors.season_denied(
            errors.NOT_LEAGUE_ELIGIBLE, "This league has no organization."
        )
    if season.status not in DECIDABLE_STATUSES:
        raise errors.season_error(
            errors.SEASON_FROZEN, "Teams can only be approved during registration."
        )
    if not season.roster_min <= len(members) <= season.roster_max:
        raise errors.season_error(
            errors.ROSTER_SIZE, "The roster is outside the allowed size."
        )
    user_ids = {m.user_id for m in members}
    eligible = set(
        OrgUser.objects.nocache()
        .filter(
            organization_id=season.league.organization_id,
            user_id__in=user_ids,
            is_active=True,
        )
        .values_list("user_id", flat=True)
    )
    if eligible != user_ids:
        raise _not_eligible()


def assign_division(
    team: SeasonTeam, actor: CustomUser, division_id: int
) -> SeasonTeam:
    with transaction.atomic():
        season = _lock_season(team.season)
        team = _lock_team(team, season)
        if (
            season.status in LOCKED_STATUSES
            or SeasonMatch.objects.filter(season=season).exists()
        ):
            raise errors.season_error(
                errors.SEASON_FROZEN, "Divisions are fixed once the schedule exists."
            )
        _require_active_team(team)
        division = _season_division(season, division_id)
        previous = team.division_id
        team.division = division
        team.save(update_fields=["division"])
        log_season(
            season,
            actor,
            SeasonLogAction.TEAM_DIVISION_CHANGED,
            team=team,
            details={"from": previous, "to": division.pk},
        )
    return team


def withdraw(team: SeasonTeam, actor: CustomUser) -> SeasonTeam:
    with transaction.atomic():
        season = _lock_season(team.season)
        team = _lock_team(team, season)
        if season.status in TERMINAL_STATUSES:
            raise errors.season_error(
                errors.SEASON_FROZEN, "This season has already finished."
            )
        _require_active_team(team)
        return withdraw_team(team, actor)
