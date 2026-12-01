from django.db import transaction

from events.signups.overrides import REASON_MAX_LENGTH
from telemetry.logging import get_logger
from tournament.broadcast import bracket_changed_on_commit
from tournament.models import Game, GameLineupRevision, Team
from tournament.models.game_lineup import LineupKind, LineupStatus
from tournament.services.game_lifecycle import (
    LineupError,
    append_lineup_revision,
    check_lineup_teams,
    lineup_correcting,
    set_game_lineup,
)

__all__ = [
    "LineupError",
    "correct_game_lineup",
    "lineup_correcting",
    "lock_game_lineup",
]

log = get_logger(__name__)

LOCK_KINDS: frozenset[str] = frozenset(
    {LineupKind.EXPLICIT_LOCK, LineupKind.LOBBY_LOCK, LineupKind.AUTOMATIC_START}
)


def _locked_game(game_id: int, using: str) -> Game:
    game = (
        Game.objects.using(using)
        .nocache()
        .select_for_update()
        .filter(pk=game_id)
        .first()
    )
    if game is None:
        raise LineupError("game_not_found", "Game not found", status_code=404)
    return game


def _check_version(game: Game, expected_version: int) -> None:
    if game.lineup_version != expected_version:
        raise LineupError(
            "stale_lineup_version",
            "The lineup changed since you loaded it. Reload and try again.",
            status_code=409,
            details={"current_version": game.lineup_version},
        )


def lock_game_lineup(
    game_id: int,
    *,
    expected_version: int,
    actor_id: int | None,
    kind: str = LineupKind.EXPLICIT_LOCK,
    using: str = "default",
) -> GameLineupRevision:
    if kind not in LOCK_KINDS:
        raise ValueError(f"Unsupported lock kind: {kind}")
    with transaction.atomic(using=using):
        game = _locked_game(game_id, using)
        active = game.active_lineup
        if active is not None:
            if (active.radiant_team_identity_id, active.dire_team_identity_id) == (
                game.radiant_team_id,
                game.dire_team_id,
            ):
                return active
            raise LineupError(
                "lineup_correction_required",
                "This game's recorded lineup differs from its teams; correct it instead.",
            )
        _check_version(game, expected_version)
        if game.historical_lineup_status == LineupStatus.UNKNOWN_PRE_ROLLOUT or (
            game.status != "pending"
            and game.radiant_team_id is not None
            and game.dire_team_id is not None
        ):
            raise LineupError(
                "lineup_correction_required",
                "This game started before its lineup was recorded; record it with a correction.",
            )
        revision = append_lineup_revision(
            game.pk,
            tournament_id=game.tournament_id,
            radiant_team_id=game.radiant_team_id,
            dire_team_id=game.dire_team_id,
            previous_id=None,
            version=game.lineup_version + 1,
            kind=kind,
            actor_id=actor_id,
            using=using,
        )
        set_game_lineup(game, revision=revision, using=using)
        bracket_changed_on_commit(game.tournament_id, game.pk)
        return revision


def _correction_team(team_id: int, game: Game, using: str) -> Team:
    if game.tournament_id is None and game.league_id is None:
        raise LineupError(
            "lineup_scope_required",
            "This game has no tournament or league to check a new team against.",
        )
    team = (
        Team.objects.using(using)
        .nocache()
        .select_related("tournament")
        .filter(pk=team_id)
        .first()
    )
    if team is None:
        raise LineupError(
            "team_not_in_tournament",
            "Lineup teams must belong to this game's tournament.",
            details={"team_ids": [team_id]},
        )
    check_lineup_teams(
        [team], tournament_id=game.tournament_id, league_id=game.league_id
    )
    return team


def correct_game_lineup(
    game_id: int,
    *,
    expected_version: int,
    actor_id: int,
    reason: str,
    radiant_team_id: int | None = None,
    dire_team_id: int | None = None,
    using: str = "default",
) -> GameLineupRevision:
    reason = (reason or "").strip()
    if not reason or len(reason) > REASON_MAX_LENGTH:
        raise LineupError(
            "lineup_reason_required",
            f"Give a reason of at most {REASON_MAX_LENGTH} characters.",
        )
    with transaction.atomic(using=using):
        game = _locked_game(game_id, using)
        _check_version(game, expected_version)
        radiant = radiant_team_id or game.radiant_team_id
        dire = dire_team_id or game.dire_team_id
        if radiant is None or dire is None or radiant == dire:
            raise LineupError(
                "lineup_requires_both_teams",
                "Both sides need a different team to record a lineup.",
            )
        changed: list[str] = []
        for side, team_id in (("radiant_team", radiant), ("dire_team", dire)):
            if getattr(game, f"{side}_id") != team_id:
                _correction_team(team_id, game, using)
                changed.append(side)
        if changed and game.winning_team_id is not None:
            raise LineupError(
                "lineup_result_must_be_unset",
                "Clear this game's result before changing its teams.",
            )
        revision = append_lineup_revision(
            game.pk,
            tournament_id=game.tournament_id,
            radiant_team_id=radiant,
            dire_team_id=dire,
            previous_id=game.active_lineup_id,
            version=game.lineup_version + 1,
            kind=LineupKind.CORRECTION,
            actor_id=actor_id,
            reason=reason,
            using=using,
        )
        lineup_correcting.send(
            sender=Game,
            game=game,
            previous=game.active_lineup,
            revision=revision,
            pair=(radiant, dire),
            using=using,
        )
        game.radiant_team_id, game.dire_team_id = radiant, dire
        set_game_lineup(game, revision=revision, using=using, update_fields=changed)
        log.info(
            "game_lineup_corrected",
            system="bracket",
            subsystem="lineup",
            game_id=game.pk,
            version=revision.version,
            changed_sides=changed,
        )
        bracket_changed_on_commit(game.tournament_id, game.pk)
        return revision
