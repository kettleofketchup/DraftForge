"""Per-signup profile reminder DMs: who is missing what, and the DM body."""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Final

from events.constants import UNMET_TRACKED_STATUSES
from events.discord.embeds import COLOR_PROFILE, SITE_URL, _event_url
from events.eligibility_contract.reasons import ReasonCode

if TYPE_CHECKING:
    from events.models import Event
    from events.schemas import EventSignupSchema, EventTaskSchema

    EmbedEvent = Event | EventTaskSchema

INACTIVE_STATUSES: Final[frozenset[str]] = frozenset(
    {"cancelled", "rejected", "dropped"}
)

GAP_TEXT: Final[dict[ReasonCode, str]] = {
    ReasonCode.STEAM_ID_MISSING: ReasonCode.STEAM_ID_MISSING.label,
    ReasonCode.PROFILE_INCOMPLETE: (
        "Profile incomplete: you need a nickname, a Steam friend ID and Discord"
    ),
    ReasonCode.DOTA_RANK_UNDECLARED: ReasonCode.DOTA_RANK_UNDECLARED.label,
    ReasonCode.RANK_SCREENSHOT_MISSING: ReasonCode.RANK_SCREENSHOT_MISSING.label,
    ReasonCode.BATTLECUP_SCREENSHOT_MISSING: (
        ReasonCode.BATTLECUP_SCREENSHOT_MISSING.label
    ),
}


def edit_profile_url() -> str:
    return f"{SITE_URL}/edit-profile"


def profile_gaps(signup: "EventSignupSchema") -> list[ReasonCode]:
    """Profile-fixable gaps for an active signup, in ``GAP_TEXT`` order."""
    if signup.status in INACTIVE_STATUSES:
        return []
    codes: set[str] = (
        set(signup.unmet_requirements)
        if signup.status in UNMET_TRACKED_STATUSES
        else set()
    )
    if signup.user_data is not None and signup.user_data.steam_account_id is None:
        codes.add(ReasonCode.STEAM_ID_MISSING)
    return [code for code in GAP_TEXT if code in codes]


def build_profile_reminder_dm(
    event: "EmbedEvent", gaps: Sequence[ReasonCode]
) -> dict[str, Any]:
    profile_url = edit_profile_url()
    lines = "\n".join(f"- {GAP_TEXT[code]}" for code in gaps)
    description = (
        f"You're signed up for **{event.name}**, but your profile is missing:\n"
        f"{lines}\n\n"
        f"Update it here: {profile_url}"
    )
    buttons: list[dict[str, Any]] = [
        {"type": 2, "style": 5, "label": "Edit profile", "url": profile_url}
    ]
    event_url = _event_url(event)
    if event_url:
        buttons.append({"type": 2, "style": 5, "label": "View event", "url": event_url})
    return {
        "embed": {
            "title": f"Complete your profile for {event.name}"[:256],
            "description": description,
            "color": COLOR_PROFILE,
        },
        "components": [{"type": 1, "components": buttons}],
    }
