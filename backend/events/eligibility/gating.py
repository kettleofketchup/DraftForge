from __future__ import annotations

from app.models import CustomUser
from events.eligibility_contract.requirements import (
    GatedMetric,
    gated_metrics,
    is_skill_gated,
    steam_id_rule,
)

__all__ = [
    "GatedMetric",
    "gated_metrics",
    "has_registered_steam_id",
    "is_skill_gated",
    "steam_id_rule",
]


def has_registered_steam_id(user: CustomUser) -> bool:
    """The single Steam ID definition: the user's stored Friend ID."""
    return user.steam_account_id is not None or user.steamid is not None
