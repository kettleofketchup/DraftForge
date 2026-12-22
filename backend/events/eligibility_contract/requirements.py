"""Which skill metrics an event gates on and when it needs a Steam ID.

Reads only event settings, so the Discord modal config can use it without
loading models.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol

from common.game import GameType, uses_steam
from events.eligibility_contract.reasons import Rule


class GatedMetric(StrEnum):
    MMR = "mmr"
    RANK_MEDAL = "rank_medal"
    BATTLE_CUP = "battlecup_tier"


class SupportsGates(Protocol):
    game_type: int
    min_mmr: int | None
    require_mmr_verified: bool
    require_steam_id: bool
    require_steam_id_for_steam_games: bool
    require_steam_id_when_skill_gated: bool
    discord_require_rank_screenshot: bool
    discord_require_battlecup_screenshot: bool
    allow_active_mmr: bool
    allow_previous_rank: bool
    allow_battlecup_rating: bool


def _rank_type_disallowed(event: SupportsGates) -> bool:
    return not (
        event.allow_active_mmr
        and event.allow_previous_rank
        and event.allow_battlecup_rating
    )


def gated_metrics(event: SupportsGates) -> frozenset[GatedMetric]:
    """Skill metrics the event's settings gate on."""
    if event.game_type != GameType.DOTA2:
        return frozenset()
    metrics: set[GatedMetric] = set()
    if event.require_mmr_verified or event.min_mmr:
        metrics.add(GatedMetric.MMR)
    rank_type_gate = _rank_type_disallowed(event)
    if event.discord_require_rank_screenshot or rank_type_gate:
        metrics.add(GatedMetric.RANK_MEDAL)
    if event.discord_require_battlecup_screenshot or rank_type_gate:
        metrics.add(GatedMetric.BATTLE_CUP)
    return frozenset(metrics)


def is_skill_gated(event: SupportsGates) -> bool:
    return bool(gated_metrics(event))


def steam_id_rule(event: SupportsGates) -> str | None:
    """The rule requiring a registered Steam ID for ``event``, or None."""
    if event.require_steam_id:
        return Rule.REQUIRE_STEAM_ID
    if event.require_steam_id_for_steam_games and uses_steam(event.game_type):
        return Rule.STEAM_DOTA_DEADLOCK
    if event.require_steam_id_when_skill_gated and is_skill_gated(event):
        return Rule.STEAM_SKILL_GATED
    return None
