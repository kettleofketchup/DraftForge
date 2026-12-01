from __future__ import annotations

from typing import TYPE_CHECKING

from .dota import DOTA_RULES
from .types import DraftAction, DraftRules

if TYPE_CHECKING:
    from draft.models import HeroDraft

__all__ = ["DOTA_RULES", "DraftAction", "DraftRules", "get_draft_rules"]


def get_draft_rules(draft: HeroDraft) -> DraftRules:
    return DOTA_RULES
