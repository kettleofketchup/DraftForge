from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from importlib import import_module
from threading import get_ident
from typing import TYPE_CHECKING, Any

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist
from django.db import connections, router, transaction
from django.db.backends.base.base import BaseDatabaseWrapper
from django.dispatch import Signal
from rest_framework.exceptions import APIException

from telemetry.logging import get_logger
from tournament.models.game_lineup import (
    GameLineupRevision,
    LineupKind,
    LineupStatus,
)
from tournament.services.team_state_recording import ensure_current_team_states

if TYPE_CHECKING:
    from tournament.models import Game, Team

log = get_logger(__name__)

SIDE_FIELDS: frozenset[str] = frozenset({"radiant_team", "dire_team", "winning_team"})
LIFECYCLE_FIELDS: frozenset[str] = frozenset(
    {
        "active_lineup",
        "lineup_version",
        "historical_lineup_status",
        "radiant_team_identity_id",
        "dire_team_identity_id",
        "winning_team_identity_id",
    }
)
TRACKED_GAME_FIELDS: frozenset[str] = SIDE_FIELDS | LIFECYCLE_FIELDS | {"status"}
STARTED_STATUSES: frozenset[str] = frozenset({"live", "completed"})
_PERSISTED_COLUMNS: tuple[str, ...] = (
    "status",
    "radiant_team_id",
    "dire_team_id",
    "winning_team_id",
    "active_lineup_id",
    "lineup_version",
    "historical_lineup_status",
    "radiant_team_identity_id",
    "dire_team_identity_id",
    "winning_team_identity_id",
)


# Sent inside the correction transaction before the game row changes, with
# ``game`` (still holding its previous teams), ``previous`` (the replaced
# revision or None), ``revision`` (None when the new pair is incomplete),
# ``pair`` (the new radiant and dire team IDs) and ``using``. A receiver
# raising LineupError rejects the correction.
lineup_correcting = Signal()

BRACKET_SAVE_REASON = "Teams reassigned by a staff bracket save."


class LineupError(APIException):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.status_code = status_code
        body: dict[str, Any] = {"error": message, "code": code}
        if details:
            body["details"] = details
        super().__init__(detail=body, code=code)


@dataclass(frozen=True)
class _RowWriteOwner:
    using: str
    connection: BaseDatabaseWrapper
    thread_id: int = field(default_factory=get_ident)


_row_owner: ContextVar[_RowWriteOwner | None] = ContextVar(
    "game_row_write_owner", default=None
)


@contextmanager
def _owned_row_writes(using: str) -> Iterator[None]:
    token = _row_owner.set(_RowWriteOwner(using, connections[using]))
    try:
        yield
    finally:
        _row_owner.reset(token)


@dataclass(frozen=True)
class _StaffBracketSave:
    actor_id: int | None
    using: str
    thread_id: int = field(default_factory=get_ident)


_staff_bracket_save: ContextVar[_StaffBracketSave | None] = ContextVar(
    "staff_bracket_save", default=None
)


@contextmanager
def staff_bracket_save(actor_id: int | None, using: str = "default") -> Iterator[None]:
    """Treat team-pair changes to recorded games as staff corrections.

    Only ``save_bracket`` (staff-only, version-checked) enters this; every
    other save still needs an explicit correction.
    """
    token = _staff_bracket_save.set(_StaffBracketSave(actor_id, using))
    try:
        yield
    finally:
        _staff_bracket_save.reset(token)


def _bracket_save_for(using: str) -> _StaffBracketSave | None:
    current = _staff_bracket_save.get()
    if current is None or current.using != using or current.thread_id != get_ident():
        return None
    return current


def game_row_writes_owned(using: str) -> bool:
    owner = _row_owner.get()
    return (
        owner is not None
        and owner.using == using
        and owner.thread_id == get_ident()
        and owner.connection is connections[using]
    )


def field_names(names: Collection[str]) -> set[str]:
    Game = apps.get_model("tournament", "Game")
    resolved: set[str] = set()
    for name in names:
        try:
            resolved.add(Game._meta.get_field(name).name)
        except FieldDoesNotExist:
            resolved.add(name)
    return resolved


def _save_game_row(game: Game, using: str, **kwargs: Any) -> None:
    with _owned_row_writes(using):
        game.save(using=using, **kwargs)


def _game_scope(game_id: int, using: str) -> tuple[int | None, int | None, int | None]:
    # team_state_payload imports Team, which imports this module through Game.
    owner = import_module("tournament.services.team_state_payload").owning_organization
    row = (
        apps.get_model("tournament", "Game")
        .objects.using(using)
        .nocache()
        .filter(pk=game_id)
        .annotate(owner=owner("tournament"))
        .values(
            "tournament_id",
            "tournament__league_id",
            "league_id",
            "league__organization_id",
            "owner",
        )
        .get()
    )
    if row["tournament_id"] is not None:
        return row["owner"], row["tournament__league_id"], row["tournament_id"]
    return row["league__organization_id"], row["league_id"], None


def check_lineup_teams(
    teams: Sequence[Team], *, tournament_id: int | None, league_id: int | None
) -> None:
    """Refuse teams outside the game's tournament, or, for a game without a
    tournament, outside the tournaments of its league."""
    if tournament_id is not None:
        code, message = (
            "team_not_in_tournament",
            "Lineup teams must belong to this game's tournament.",
        )
        foreign = [t.pk for t in teams if t.tournament_id != tournament_id]
    elif league_id is not None:
        code, message = (
            "team_not_in_league",
            "Lineup teams must belong to a tournament of this game's league.",
        )
        foreign = [
            t.pk
            for t in teams
            if t.tournament is None or t.tournament.league_id != league_id
        ]
    else:
        return
    if foreign:
        raise LineupError(code, message, details={"team_ids": sorted(foreign)})


def append_lineup_revision(
    game_id: int,
    *,
    tournament_id: int | None,
    radiant_team_id: int | None,
    dire_team_id: int | None,
    previous_id: object | None,
    version: int,
    kind: str,
    actor_id: int | None = None,
    reason: str = "",
    using: str = "default",
) -> GameLineupRevision:
    if radiant_team_id is None or dire_team_id is None:
        raise LineupError(
            "lineup_requires_both_teams", "Both sides need a team to lock a lineup."
        )
    if radiant_team_id == dire_team_id:
        raise LineupError(
            "lineup_requires_both_teams", "A lineup needs two different teams."
        )
    Team = apps.get_model("tournament", "Team")
    teams = list(
        Team.objects.using(using)
        .nocache()
        .select_related("tournament")
        .filter(pk__in=[radiant_team_id, dire_team_id])
    )
    if len(teams) != 2:
        raise LineupError(
            "lineup_requires_both_teams", "Both sides need an existing team."
        )
    organization_id, league_id, scope_tournament_id = _game_scope(game_id, using)
    check_lineup_teams(teams, tournament_id=tournament_id, league_id=league_id)
    if previous_id is None and version > 1:
        # A released pin still precedes the next revision in the chain.
        previous_id = (
            GameLineupRevision.objects.using(using)
            .filter(game_identity_id=game_id, version=version - 1)
            .values_list("pk", flat=True)
            .get()
        )
    states = ensure_current_team_states(teams, using=using, action="lineup_capture")
    revision = GameLineupRevision.objects.using(using).create(
        game_identity_id=game_id,
        tournament_id=scope_tournament_id,
        league_id=league_id,
        organization_id=organization_id,
        version=version,
        previous_id=previous_id,
        kind=kind,
        radiant_state=states[radiant_team_id],
        dire_state=states[dire_team_id],
        radiant_team_identity_id=radiant_team_id,
        dire_team_identity_id=dire_team_id,
        actor_id=actor_id,
        reason=reason,
    )
    log.info(
        "game_lineup_recorded",
        system="bracket",
        subsystem="lineup",
        game_id=game_id,
        tournament_id=scope_tournament_id,
        revision_id=str(revision.pk),
        version=version,
        kind=kind,
    )
    return revision


def _identity(
    new_fk: int | None, old_fk: int | None, old_identity: int | None
) -> int | None:
    if new_fk is not None:
        return new_fk
    return old_identity if old_fk is None else None


def _releases_lobby_lock(
    active_id: object | None, old_status: str, new_status: str, using: str
) -> bool:
    """A pending game's automatic lobby lock gives way to a bracket team change.

    Auto lobbies lock every eligible pending game, and the lobby receivers
    close and recreate a pregame lobby whose teams change. The released
    revision stays in the game's history; staff locks and corrections still
    require a correction.
    """
    if active_id is None or old_status != "pending" or new_status != "pending":
        return False
    return (
        GameLineupRevision.objects.using(using)
        .filter(pk=active_id, kind=LineupKind.LOBBY_LOCK)
        .exists()
    )


def release_pending_lineup(
    game: Game,
    *,
    actor_id: int | None,
    cause: str,
    using: str | None = None,
) -> bool:
    """Unpin a pending game so the bracket can move a team out of it.

    The released revision stays in the game's history and the version is kept,
    so the next lock links to it. Started games are never released.
    """
    db = using or router.db_for_write(type(game), instance=game)
    with transaction.atomic(using=db):
        persisted = (
            type(game)
            .objects.using(db)
            .nocache()
            .select_for_update()
            .filter(pk=game.pk)
            .values("status", "active_lineup_id")
            .first()
        )
        if (
            persisted is None
            or persisted["active_lineup_id"] is None
            or persisted["status"] != "pending"
        ):
            return False
        with _owned_row_writes(db):
            type(game).objects.using(db).filter(pk=game.pk).update(
                active_lineup=None,
                historical_lineup_status=LineupStatus.LIVE_PREVIEW,
            )
    game.active_lineup = None
    game.historical_lineup_status = LineupStatus.LIVE_PREVIEW
    log.info(
        "game_lineup_released",
        system="bracket",
        subsystem="lineup",
        game_id=game.pk,
        revision_id=str(persisted["active_lineup_id"]),
        actor_id=actor_id,
        cause=cause,
    )
    return True


def _correct_for_bracket_save(
    game: Game,
    *,
    pair: tuple[int | None, int | None],
    active_id: object | None,
    version: int,
    status: str,
    actor_id: int | None,
    using: str,
) -> tuple[object | None, int, str]:
    revision: GameLineupRevision | None = None
    if None not in pair and pair[0] != pair[1]:
        revision = append_lineup_revision(
            game.pk,
            tournament_id=game.tournament_id,
            radiant_team_id=pair[0],
            dire_team_id=pair[1],
            previous_id=active_id,
            version=version + 1,
            kind=LineupKind.BRACKET_SAVE,
            actor_id=actor_id,
            reason=BRACKET_SAVE_REASON,
            using=using,
        )
    lineup_correcting.send(
        sender=type(game),
        game=type(game).objects.using(using).nocache().get(pk=game.pk),
        previous=(
            None
            if active_id is None
            else GameLineupRevision.objects.using(using).get(pk=active_id)
        ),
        revision=revision,
        pair=pair,
        using=using,
    )
    log.info(
        "game_lineup_bracket_save_corrected",
        system="bracket",
        subsystem="lineup",
        game_id=game.pk,
        actor_id=actor_id,
        previous_revision_id=None if active_id is None else str(active_id),
        revision_id=None if revision is None else str(revision.pk),
    )
    if revision is not None:
        return revision.pk, revision.version, LineupStatus.LOCKED
    if status in STARTED_STATUSES:
        return None, version, LineupStatus.NO_COMPLETE_LINEUP
    return None, version, LineupStatus.LIVE_PREVIEW


def save_game_transition(
    game: Game,
    *,
    update_fields: Collection[str] | None = None,
    using: str | None = None,
    **save_kwargs: Any,
) -> None:
    db = using or router.db_for_write(type(game), instance=game)
    fields = None if update_fields is None else field_names(update_fields)
    with transaction.atomic(using=db):
        persisted: dict[str, Any] | None = None
        if not game._state.adding and game.pk is not None:
            persisted = (
                type(game)
                .objects.using(db)
                .nocache()
                .select_for_update()
                .filter(pk=game.pk)
                .values(*_PERSISTED_COLUMNS)
                .first()
            )
        if persisted is None:
            if game.historical_lineup_status != LineupStatus.UNKNOWN_PRE_ROLLOUT:
                game.historical_lineup_status = LineupStatus.LIVE_PREVIEW
            game.active_lineup_id = None
            game.lineup_version = 0
            for side in SIDE_FIELDS:
                setattr(game, f"{side}_identity_id", getattr(game, f"{side}_id"))
            pending = game.status
            if pending not in STARTED_STATUSES:
                _save_game_row(game, db, **save_kwargs)
                return
            game.status = "pending"
            _save_game_row(game, db, **save_kwargs)
            persisted = {name: getattr(game, name) for name in _PERSISTED_COLUMNS}
            game.status = pending
            fields = {"status"}
            update_fields = ["status"]

        def written(name: str) -> bool:
            return fields is None or name in fields

        new = {
            name: getattr(game, f"{name}_id")
            if written(name)
            else persisted[f"{name}_id"]
            for name in SIDE_FIELDS
        }
        status = game.status if written("status") else persisted["status"]
        active_id = persisted["active_lineup_id"]
        version = persisted["lineup_version"]
        lineup_status = persisted["historical_lineup_status"]
        pair = (new["radiant_team"], new["dire_team"])
        old_pair = (persisted["radiant_team_id"], persisted["dire_team_id"])
        if pair != old_pair and _releases_lobby_lock(
            active_id, persisted["status"], status, db
        ):
            log.info(
                "game_lineup_lobby_lock_released",
                system="bracket",
                subsystem="lineup",
                game_id=game.pk,
                revision_id=str(active_id),
            )
            active_id = None
            lineup_status = LineupStatus.LIVE_PREVIEW
        if pair != old_pair and (
            active_id is not None or persisted["status"] in STARTED_STATUSES
        ):
            bracket_save = _bracket_save_for(db)
            if bracket_save is None:
                raise LineupError(
                    "lineup_correction_required",
                    "This game's lineup is recorded; correct it instead of reassigning teams.",
                    details={"game_id": game.pk},
                )
            active_id, version, lineup_status = _correct_for_bracket_save(
                game,
                pair=pair,
                active_id=active_id,
                version=version,
                status=status,
                actor_id=bracket_save.actor_id,
                using=db,
            )
        if (
            active_id is None
            and lineup_status
            in (LineupStatus.LIVE_PREVIEW, LineupStatus.NO_COMPLETE_LINEUP)
            and status in STARTED_STATUSES
            and persisted["status"] not in STARTED_STATUSES
        ):
            if None in pair or pair[0] == pair[1]:
                lineup_status = LineupStatus.NO_COMPLETE_LINEUP
            else:
                revision = append_lineup_revision(
                    game.pk,
                    tournament_id=game.tournament_id,
                    radiant_team_id=pair[0],
                    dire_team_id=pair[1],
                    previous_id=None,
                    version=version + 1,
                    kind=(
                        LineupKind.AUTOMATIC_START
                        if status == "live"
                        else LineupKind.UNPLAYED_RESULT
                    ),
                    using=db,
                )
                active_id, version = revision.pk, revision.version
                lineup_status = LineupStatus.LOCKED
        elif lineup_status == LineupStatus.NO_COMPLETE_LINEUP and status == "pending":
            lineup_status = LineupStatus.LIVE_PREVIEW
        game.active_lineup_id = active_id
        game.lineup_version = version
        game.historical_lineup_status = lineup_status
        for side in SIDE_FIELDS:
            setattr(
                game,
                f"{side}_identity_id",
                _identity(
                    new[side],
                    persisted[f"{side}_id"],
                    persisted[f"{side}_identity_id"],
                ),
            )
        save_kwargs.pop("force_insert", None)
        _save_game_row(
            game,
            db,
            update_fields=(
                None if fields is None else sorted(fields | LIFECYCLE_FIELDS)
            ),
            **save_kwargs,
        )


def set_game_lineup(
    game: Game,
    *,
    revision: GameLineupRevision,
    using: str,
    update_fields: Collection[str] = (),
) -> None:
    game.active_lineup = revision
    game.lineup_version = revision.version
    game.historical_lineup_status = LineupStatus.LOCKED
    for side in SIDE_FIELDS:
        side_id = getattr(game, f"{side}_id")
        if side_id is not None:
            setattr(game, f"{side}_identity_id", side_id)
    _save_game_row(
        game, using, update_fields=sorted(set(update_fields) | LIFECYCLE_FIELDS)
    )
