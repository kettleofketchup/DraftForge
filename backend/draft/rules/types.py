from dataclasses import dataclass
from typing import Literal

DraftAction = Literal["pick", "ban"]


@dataclass(frozen=True, slots=True)
class DraftRules:
    hero_ids: tuple[int, ...]
    sequence: tuple[tuple[bool, DraftAction], ...]
