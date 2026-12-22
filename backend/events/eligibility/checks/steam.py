"""A registered Steam ID: required by ``require_steam_id``, by Steam games, or
by skill-gated events, as the event's settings choose."""

from __future__ import annotations

from dataclasses import replace

from events.eligibility.checks.requirements import requirement_reason
from events.eligibility.context import EvalContext
from events.eligibility.gating import has_registered_steam_id, steam_id_rule
from events.eligibility_contract.reasons import Reason, ReasonCode


def check_steam(ctx: EvalContext) -> list[Reason]:
    rule = steam_id_rule(ctx.event)
    if rule is None or has_registered_steam_id(ctx.user):
        return []
    return [replace(requirement_reason(ReasonCode.STEAM_ID_MISSING), rule=rule)]
