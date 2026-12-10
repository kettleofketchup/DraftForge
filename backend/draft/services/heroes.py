"""Hero ID catalogue and availability; no execution-service dependencies."""

from draft.models import HeroDraft
from draft.rules import get_draft_rules


def get_available_heroes(draft: HeroDraft) -> list[int]:
    """Return list of hero IDs not yet picked or banned."""
    used_heroes = set(
        draft.rounds.exclude(hero_id=None).values_list("hero_id", flat=True)
    )

    return [h for h in get_draft_rules(draft).hero_ids if h not in used_heroes]
