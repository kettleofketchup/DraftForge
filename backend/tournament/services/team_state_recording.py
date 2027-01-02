from __future__ import annotations

from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from importlib import import_module
from threading import get_ident
from typing import TYPE_CHECKING

from django.apps import apps
from django.db import connections, transaction
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.models import Model, OuterRef, Q, Subquery

from common.cache_utils import invalidate_after_commit
from tournament.models.team_state import TeamState
from tournament.state_types import TeamStatePayload

if TYPE_CHECKING:
    from tournament.models import Team, TeamLog


@dataclass(frozen=True)
class ObservedTeam:
    identity_id: int
    tournament_id: int | None
    organization_id: int | None
    payload: TeamStatePayload


@dataclass
class TeamStateChange:
    using: str
    actor_id: int | None
    action: str
    reason: str
    connection: BaseDatabaseWrapper
    thread_id: int = field(default_factory=get_ident)
    before: dict[int, ObservedTeam | None] = field(default_factory=dict)
    log_ids: set[int] = field(default_factory=set)

    def bind_log(self, log: TeamLog) -> None:
        if log._state.db != self.using:
            raise ValueError("Team log must use the recording connection.")
        self.log_ids.add(log.pk)

    def include(self, team_ids: Collection[int]) -> None:
        Team = _model("Team")
        ids = sorted(set(team_ids) - self.before.keys())
        teams = list(
            Team.objects.using(self.using)
            .nocache()
            .select_for_update()
            .filter(pk__in=ids)
            .order_by("pk")
        )
        self.before.update({team_id: None for team_id in ids})
        self.before.update(observe_teams(teams, self.using))


# tournament.models.team imports this module, so live models resolve lazily.
def _model(name: str) -> type[Model]:
    return apps.get_model("tournament", name)


PROD_IMPORT_REASON = "Imported from production"

RUNTIME_TEAM_FIELDS: frozenset[str] = frozenset(
    {"draft_reserve_ms", "draft_is_ready", "draft_is_connected", "draft_has_connected"}
)


def require_team_write(
    fields: Collection[str], team_ids: Collection[int], using: str
) -> None:
    if set(fields) <= RUNTIME_TEAM_FIELDS or not team_ids:
        return
    owner = recording_owner(using)
    if owner is None or not set(team_ids) <= owner.before.keys():
        raise RuntimeError(
            "Tracked team writes require a team state change covering every team."
        )


_owner: ContextVar[TeamStateChange | None] = ContextVar(
    "team_state_owner", default=None
)


def recording_owner(using: str = "default") -> TeamStateChange | None:
    owner = _owner.get()
    if owner is None:
        return None
    if (
        owner.using != using
        or owner.thread_id != get_ident()
        or owner.connection is not connections[using]
    ):
        raise RuntimeError(
            "Team state owner belongs to a different connection or thread."
        )
    return owner


def observe_teams(teams: list[Team], using: str) -> dict[int, ObservedTeam]:
    # Payload capture imports Team; resolve it after model loading.
    captured = import_module(
        "tournament.services.team_state_payload"
    ).capture_scoped_payloads(teams, using=using)
    return {
        team.pk: ObservedTeam(
            team.pk,
            team.tournament_id,
            captured[team.pk].organization_id,
            captured[team.pk].payload,
        )
        for team in teams
    }


def _latest(identity_id: int, using: str) -> TeamState | None:
    return (
        TeamState.objects.using(using)
        .filter(team_identity_id=identity_id)
        .order_by("-revision")
        .first()
    )


def _matches(state: TeamState, observation: ObservedTeam) -> bool:
    return (
        state.payload == observation.payload
        and state.tournament_id == observation.tournament_id
        and state.organization_id == observation.organization_id
    )


def _append_state(observation: ObservedTeam, origin: str, using: str) -> TeamState:
    latest = _latest(observation.identity_id, using)
    return TeamState.objects.using(using).create(
        team_identity_id=observation.identity_id,
        revision=latest.revision + 1 if latest else 1,
        origin=origin,
        organization_id=observation.organization_id,
        league_id=observation.payload["rating_context"]["league_id"],
        tournament_id=observation.tournament_id,
        payload=observation.payload,
    )


def _record_log(
    observation: ObservedTeam,
    previous: TeamState | None,
    current: TeamState,
    action: str,
    using: str,
    *,
    actor_id: int | None = None,
    reason: str = "",
) -> None:
    TeamLog = _model("TeamLog")
    Team = _model("Team")
    exists = (
        Team.objects.using(using).nocache().filter(pk=observation.identity_id).exists()
    )
    row = TeamLog.objects.using(using).create(
        team_id=observation.identity_id if exists else None,
        team_snapshot_id=observation.identity_id,
        team_name=observation.payload["name"],
        tournament_id=observation.tournament_id,
        organization_id=current.organization_id,
        action=action,
        via="system",
        actor_id=actor_id,
        reason=reason,
        before_state=previous,
        after_state=current,
        details={
            "before": dict(previous.payload) if previous else {},
            "after": dict(observation.payload),
        },
    )
    # team_signals imports tournament.models, which imports this module.
    signals = import_module("tournament.services.team_signals")
    signals.send_roster_changed_on_commit(signals.change_from_log(row))


def _record_deletion_log(
    before: ObservedTeam, previous: TeamState, owner: TeamStateChange
) -> None:
    TeamLog = _model("TeamLog")
    Tournament = _model("Tournament")
    row = TeamLog.objects.using(owner.using).create(
        team_id=None,
        team_snapshot_id=before.identity_id,
        team_name=before.payload["name"],
        tournament_id=before.tournament_id,
        organization_id=previous.organization_id,
        action="team_deleted",
        via="system",
        actor_id=owner.actor_id,
        reason=owner.reason,
        before_state=previous,
        after_state=None,
        details={"before": dict(previous.payload)},
    )
    if (
        before.tournament_id is not None
        and Tournament.objects.using(owner.using)
        .nocache()
        .filter(pk=before.tournament_id)
        .exists()
    ):
        signals = import_module("tournament.services.team_signals")
        signals.send_roster_changed_on_commit(signals.change_from_log(row))


def _ensure_observation(
    observation: ObservedTeam, origin: str, using: str
) -> TeamState:
    previous = _latest(observation.identity_id, using)
    if previous is not None and _matches(previous, observation):
        return previous
    action = "rollout_baseline" if previous is None else origin
    current = _append_state(observation, action, using)
    _record_log(observation, previous, current, action, using)
    return current


def _continues_creation(
    previous: TeamState | None, after: ObservedTeam, using: str
) -> bool:
    if (
        previous is None
        or previous.origin != "creation"
        or previous.tournament_id != after.tournament_id
        or previous.organization_id != after.organization_id
    ):
        return False
    if (
        TeamState.objects.using(using)
        .filter(team_identity_id=previous.team_identity_id)
        .exclude(origin="creation")
        .exists()
    ):
        return False
    captain = after.payload["captain_id"]
    unchanged = {
        key: value for key, value in after.payload.items() if key != "member_ids"
    }
    before = {
        key: value for key, value in previous.payload.items() if key != "member_ids"
    }
    return (
        captain is not None
        and not previous.payload["member_ids"]
        and after.payload["member_ids"] == [captain]
        and unchanged == before
    )


def _finalize(owner: TeamStateChange) -> None:
    Team = _model("Team")
    TeamLog = _model("TeamLog")
    teams = {
        team.pk: team
        for team in Team.objects.using(owner.using)
        .nocache()
        .filter(pk__in=owner.before)
        .order_by("pk")
    }
    observed = observe_teams(list(teams.values()), owner.using)
    for team_id, before in sorted(owner.before.items()):
        previous = (
            _ensure_observation(before, "capture_refresh", owner.using)
            if before
            else None
        )
        logs = TeamLog.objects.using(owner.using).filter(
            pk__in=owner.log_ids,
            team_snapshot_id=team_id,
            before_state__isnull=True,
            after_state__isnull=True,
        )
        team = teams.get(team_id)
        if team is None:
            if logs.exists():
                logs.update(before_state=previous, after_state=None)
            elif previous is not None:
                _record_deletion_log(before, previous, owner)
            continue
        after = observed[team_id]
        if previous is not None and _matches(previous, after):
            logs.update(before_state=previous, after_state=previous)
            continue
        creation = before is None or _continues_creation(previous, after, owner.using)
        current = _append_state(
            after, "creation" if creation else "mutation", owner.using
        )
        invalidate_after_commit(
            team, *([team.tournament] if team.tournament_id is not None else [])
        )
        if logs.exists():
            logs.update(before_state=previous, after_state=current)
        else:
            _record_log(
                after,
                previous,
                current,
                "creation" if creation else owner.action,
                owner.using,
                actor_id=owner.actor_id,
                reason=owner.reason,
            )


@contextmanager
def team_state_change(
    team_ids: Collection[int] | Callable[[], Collection[int]],
    *,
    using: str = "default",
    actor_id: int | None = None,
    action: str = "state_change",
    reason: str = "",
) -> Iterator[TeamStateChange]:
    parent = recording_owner(using)
    with transaction.atomic(using=using):
        frame = TeamStateChange(using, actor_id, action, reason, connections[using])
        frame.include(team_ids() if callable(team_ids) else team_ids)
        token = _owner.set(frame)
        try:
            if parent is None:
                for before in frame.before.values():
                    if before is not None:
                        _ensure_observation(before, "capture_refresh", using)
            yield frame
            if parent is None:
                _finalize(frame)
            else:
                for team_id, before in frame.before.items():
                    parent.before.setdefault(team_id, before)
                parent.log_ids.update(frame.log_ids)
        finally:
            _owner.reset(token)


def team_ids_for_people(
    user_ids: Collection[int], *, using: str = "default"
) -> list[int]:
    people = Q(captain_id__in=user_ids) | Q(deputy_captain_id__in=user_ids)
    for relation in ("members", "dropin_members", "left_members"):
        people |= Q(**{f"{relation}__in": user_ids})
    people |= Q(league_users__user_id__in=user_ids)
    return sorted(
        set(
            _model("Team")
            .objects.using(using)
            .nocache()
            .filter(people)
            .values_list("pk", flat=True)
        )
    )


def delete_recorded_teams(
    team_ids: Collection[int],
    *,
    using: str = "default",
    actor_id: int | None = None,
    reason: str = "",
) -> tuple[int, dict[str, int]]:
    ids = sorted(set(team_ids))
    with team_state_change(
        ids, using=using, actor_id=actor_id, action="team_deleted", reason=reason
    ):
        return _model("Team").objects.using(using).filter(pk__in=ids).delete()


def ensure_current_team_state(
    team: Team, *, origin: str = "capture_refresh", using: str = "default"
) -> TeamState:
    with team_state_change([team.pk], using=using, action=origin) as owner:
        observation = owner.before[team.pk]
        if observation is None:
            raise ValueError("Cannot capture a missing team.")
        return _ensure_observation(observation, origin, using)


def ensure_current_team_states(
    teams: Collection[Team],
    *,
    using: str = "default",
    action: str = "capture_refresh",
) -> dict[int, TeamState]:
    """Latest state per team, recording a refresh only where the capture differs."""
    if recording_owner(using) is not None:
        raise RuntimeError("Capture current states after team recording settles.")
    ordered = sorted(teams, key=lambda team: team.pk)
    if not ordered:
        return {}
    with transaction.atomic(using=using, savepoint=False):
        observed = observe_teams(ordered, using)
        newest = (
            TeamState.objects.using(using)
            .filter(team_identity_id=OuterRef("team_identity_id"))
            .order_by("-revision")
            .values("revision")[:1]
        )
        latest = {
            state.team_identity_id: state
            for state in TeamState.objects.using(using).filter(
                team_identity_id__in=observed, revision=Subquery(newest)
            )
        }
        current: dict[int, TeamState] = {}
        for team_id, observation in observed.items():
            previous = latest.get(team_id)
            if previous is not None and _matches(previous, observation):
                current[team_id] = previous
                continue
            origin = "rollout_baseline" if previous is None else "capture_refresh"
            state = _append_state(observation, origin, using)
            _record_log(
                observation,
                previous,
                state,
                origin if previous is None else action,
                using,
            )
            current[team_id] = state
        return current
