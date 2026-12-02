"""Lobby triggers: game saves and hero draft completion.

- A game that becomes eligible (both teams set, tournament in `auto` mode,
  see lobby.services) gets a create task once the save commits. The
  reconcile task's sweep catches anything this misses.
- When a game's teams change while its lobby has not started, the lobby is
  ended here and closed in dota_lobby, and a new one is requested for the new
  teams, so a lobby's roster always matches the bracket.
- When a game is completed (or gets a winner) while its lobby has not
  started, for example a forfeit decided with advance-winner, the lobby is
  ended and closed so it does not hold a bot.
- A deleted game's lobby is closed in dota_lobby before the row goes with it.
- When a hero draft completes with the other side choice than the lobby was
  created with, the lobby's teams are flipped.
- A lineup correction that would change an already-sent invitation is
  refused while the game has an active lobby: a pregame lobby whose teams
  change is closed and recreated by the game-save receiver above, but a
  roster recapture for the same teams, or any change once the match is under
  way, needs the lobby closed first.

Nothing here runs while DOTA_LOBBY_ENABLED is off.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver

from draft.models import HeroDraft
from lobby import broadcast, services
from lobby.models import GameLobby
from lobby.tasks import close_dota_lobby, create_dota_lobby, flip_lobby_sides
from telemetry.logging import get_logger
from tournament.models import Game, GameLineupRevision
from tournament.services.game_lineup import LineupError, lineup_correcting

log = get_logger(__name__)

_LOG = {"system": "lobby", "subsystem": "signals"}


def _close_for_team_change(game_lobby: GameLobby) -> None:
    services.close_lobby(game_lobby, services.TEAMS_CHANGED)
    log.info(
        "lobby_closed_teams_changed",
        game_id=game_lobby.game_id,
        game_lobby_id=game_lobby.pk,
        lobby_id=game_lobby.lobby_id,
        **_LOG,
    )
    broadcast.lobby_changed_on_commit(game_lobby, bracket_changed=False)


def _close_for_game_completed(game_lobby: GameLobby) -> None:
    services.close_lobby(game_lobby, services.GAME_COMPLETED)
    log.info(
        "lobby_closed_game_completed",
        game_id=game_lobby.game_id,
        game_lobby_id=game_lobby.pk,
        lobby_id=game_lobby.lobby_id,
        **_LOG,
    )
    broadcast.lobby_changed_on_commit(game_lobby, bracket_changed=False)


@receiver(post_save, sender="tournament.Game", dispatch_uid="lobby_game_saved")
def lobby_on_game_saved(
    sender: type, instance: Game, raw: bool = False, **kwargs: object
) -> None:
    if raw or not services.is_enabled() or not instance.tournament_id:
        return
    game = instance
    with transaction.atomic():
        current = (
            GameLobby.objects.select_for_update()
            .filter(game_id=game.pk, ended=False)
            .first()
        )
        if current is not None and services.lobby_teams(current) != services.game_teams(
            game
        ):
            if current.state in services.PREGAME_STATES:
                _close_for_team_change(current)
                current = None
            else:
                log.warning(
                    "lobby_teams_changed_in_game",
                    game_id=game.pk,
                    game_lobby_id=current.pk,
                    state=current.state,
                    **_LOG,
                )
        if (
            current is not None
            and current.state in services.PREGAME_STATES
            and (game.status == "completed" or game.winning_team_id is not None)
        ):
            # Decided without the lobby's match: nobody will play in it.
            _close_for_game_completed(current)
            return
        if current is not None:
            return
        if not (
            game.radiant_team_id and game.dire_team_id and game.status == "pending"
        ):
            return
        if not services.lobby_eligibility(game).ok:
            return

    game_pk = game.pk
    log.info("lobby_auto_create_queued", game_id=game_pk, **_LOG)
    transaction.on_commit(lambda: create_dota_lobby.delay(game_pk, trigger="auto"))


@receiver(post_save, sender="draft.HeroDraft", dispatch_uid="lobby_herodraft_saved")
def lobby_on_herodraft_saved(
    sender: type, instance: HeroDraft, raw: bool = False, **kwargs: object
) -> None:
    if raw or not services.is_enabled() or instance.state != "completed":
        return
    game_lobby = (
        GameLobby.objects.select_related("game")
        .filter(game_id=instance.game_id, ended=False)
        .first()
    )
    if game_lobby is None or not services.wants_flip(game_lobby):
        return

    pk, lobby_id = game_lobby.pk, game_lobby.lobby_id
    radiant_ref = services.team_ref(game_lobby.dire_team_id)
    log.info("lobby_flip_queued", game_id=instance.game_id, game_lobby_id=pk, **_LOG)
    transaction.on_commit(lambda: flip_lobby_sides.delay(pk, lobby_id, radiant_ref))


@receiver(pre_delete, sender="tournament.Game", dispatch_uid="lobby_game_deleted")
def lobby_on_game_deleted(sender: type, instance: Game, **kwargs: object) -> None:
    """Close the deleted game's lobby, which would otherwise hold a bot."""
    if not services.is_enabled():
        return

    for row in GameLobby.objects.filter(
        game_id=instance.pk,
        ended=False,
        lobby_id__isnull=False,
        state__in=services.PREGAME_STATES,
    ):
        pk, lobby_id = row.pk, row.lobby_id
        log.info(
            "lobby_closed_game_deleted", game_id=instance.pk, lobby_id=lobby_id, **_LOG
        )
        transaction.on_commit(
            lambda pk=pk, lobby_id=lobby_id: close_dota_lobby.delay(pk, lobby_id)
        )


@receiver(lineup_correcting, dispatch_uid="lobby_lineup_correcting")
def lobby_on_lineup_correcting(
    sender: type,
    game: Game,
    previous: GameLineupRevision | None,
    revision: GameLineupRevision | None,
    pair: tuple[int | None, int | None],
    using: str = "default",
    **kwargs: object,
) -> None:
    if not services.is_enabled():
        return
    current = (
        GameLobby.objects.using(using)
        .select_for_update()
        .filter(game_id=game.pk, ended=False)
        .first()
    )
    if current is None:
        return
    if frozenset(pair) != services.lobby_teams(current):
        if current.state in services.PREGAME_STATES:
            return
    elif (
        revision is not None
        and previous is not None
        and (
            previous.radiant_state_id,
            previous.dire_state_id,
        )
        == (
            revision.radiant_state_id,
            revision.dire_state_id,
        )
    ):
        return
    log.info(
        "lobby_blocks_lineup_correction",
        game_id=game.pk,
        game_lobby_id=current.pk,
        state=current.state,
        **_LOG,
    )
    raise LineupError(
        "lineup_active_lobby",
        "This game has an active lobby with the current lineup. Close the lobby "
        "before recording a different lineup.",
        status_code=409,
        details={"lobby_state": current.state},
    )
