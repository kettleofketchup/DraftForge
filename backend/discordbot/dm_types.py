from dataclasses import dataclass
from typing import Literal

from discordbot.models import DMStatus

DM_STALE_CLAIM_S: int = 600
PERMANENT_DM_ERROR_CODES: frozenset[int] = frozenset({50007, 10013, 50278})
ErrorClass = Literal[
    "pre_send", "rate_limit_timeout", "before_send_failed", "permanent"
]


@dataclass(frozen=True)
class ClaimResult:
    id: int
    granted: bool
    status: DMStatus
    attempts: int
    created: bool
