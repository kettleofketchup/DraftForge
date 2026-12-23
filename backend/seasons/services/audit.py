from typing import Any

from app.models import CustomUser
from seasons.models import Season, SeasonLog, SeasonTeam

Actor = CustomUser | None


def actor_id(actor: Actor) -> int | None:
    return actor.pk if actor is not None else None


def log_season(
    season: Season,
    actor: Actor,
    action: str,
    *,
    team: SeasonTeam | None = None,
    user: CustomUser | None = None,
    details: dict[str, Any] | None = None,
) -> SeasonLog:
    return SeasonLog.objects.create(
        season=season,
        actor=actor,
        action=action,
        target_team=team,
        target_user=user,
        details=details or {},
    )
