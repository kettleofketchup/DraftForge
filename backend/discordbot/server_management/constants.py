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
