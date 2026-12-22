from django.db import models


class GameType(models.IntegerChoices):
    """Integer codes for the supported games.

    Re-exported from `app.models`. KEEP IN SYNC with frontend:
    `frontend/app/components/game/constants.ts` (`GAME_TYPE`). When adding a new game, update BOTH files. The numeric IDs
    MUST match — they are persisted in `Event.game_type`,
    `OrgEventDefaults.game_type`, etc.
    """

    DOTA2 = 1, "Dota 2"
    DEADLOCK = 2, "Deadlock"


# Games whose players are identified by a Steam account.
STEAM_GAMES: frozenset[GameType] = frozenset({GameType.DOTA2, GameType.DEADLOCK})


def uses_steam(game_type: int | None) -> bool:
    return game_type in STEAM_GAMES
