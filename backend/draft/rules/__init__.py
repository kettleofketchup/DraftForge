from __future__ import annotations

from typing import TYPE_CHECKING

from draft.catalogs.validation import ConfigurationError, validate_snapshot
from draft.services.configuration.registry import RegistrySubject, registry_for_subject

from .dota import DOTA_RULES
from .types import DraftAction, DraftRules

if TYPE_CHECKING:
    from draft.models import HeroDraft

__all__ = ["DOTA_RULES", "DraftAction", "DraftRules", "get_draft_rules"]


def get_draft_rules(draft: HeroDraft) -> DraftRules:
    if not draft.draft_config:
        raise ConfigurationError(
            "draft_configuration_missing", "Draft configuration snapshot is missing."
        )
    subject = RegistrySubject(kind="draft", pk=draft.pk) if draft.pk else None
    config = validate_snapshot(
        draft.draft_config, registry=registry_for_subject(subject)
    )
    return DraftRules(
        hero_ids=config.eligible_hero_ids,
        sequence=tuple((step.team == "first", step.action) for step in config.sequence),
    )
