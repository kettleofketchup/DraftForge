import re
from collections.abc import Iterable
from functools import reduce
from operator import or_

from discordbot.permissions.flags import BIT
from discordbot.permissions.flags import PermissionFlag as F


def _mask(*flags: F) -> int:
    return reduce(or_, (BIT[flag] for flag in flags), 0)


_VOICE_STAFF = (
    F.VIEW_CHANNEL,
    F.CONNECT,
    F.SPEAK,
    F.MOVE_MEMBERS,
    F.MUTE_MEMBERS,
    F.DEAFEN_MEMBERS,
)

SERVER_MANAGEMENT_BITS: int = _mask(*_VOICE_STAFF, F.MANAGE_CHANNELS, F.MANAGE_ROLES)
MANAGEABLE_OVERWRITE_MASK: int = SERVER_MANAGEMENT_BITS | _mask(
    F.SEND_MESSAGES, F.READ_MESSAGE_HISTORY
)
DEFAULT_ADMIN_ALLOW: int = SERVER_MANAGEMENT_BITS
DEFAULT_STAFF_ALLOW: int = _mask(*_VOICE_STAFF)

SNOWFLAKE_RE: re.Pattern[str] = re.compile(r"^\d{17,20}$")
CATEGORY_CAP = 5
LEASE_TTL_S = 330
PENDING_TTL_S = 60


def org_lease_key(org_id: int) -> str:
    return f"dsm_lease:{org_id}"


def pending_key(org_id: int) -> str:
    return f"dsm_sync_pending:{org_id}"


def mask_to_names(mask: int) -> list[str]:
    return [flag.value for flag in F if mask & BIT[flag]]


def names_to_mask(names: Iterable[str]) -> int:
    mask = 0
    for name in names:
        try:
            bit = BIT[F(name)]
        except ValueError:
            raise ValueError(name) from None
        if not bit & MANAGEABLE_OVERWRITE_MASK:
            raise ValueError(name)
        mask |= bit
    return mask


CATEGORY_CHILD_LIMIT = 50
MAX_DELETE_ATTEMPTS = 12
TEAM_LIMIT_MIN = 1
TEAM_LIMIT_MAX = 99
DEFAULT_TEAM_SIZE = 5


def scope_job_key(kind: str, pk: int) -> str:
    return f"dsm_scope_job:{kind}:{pk}"


def cleanup_lease_key(lease_id: str) -> str:
    return f"dsm_cleanup_lease:{lease_id}"
