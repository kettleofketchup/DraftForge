from typing import Final

ORG_NAME: Final[str] = "Notification Preset Org"
ADMIN_USERNAME: Final[str] = "notify_preset_admin"
OPT_OUT_GROUPS: Final[tuple[str, ...]] = ("roster_changes", "pre_game_reminders")
ESSENTIAL_KEYS: Final[tuple[str, ...]] = (
    "rsvp.confirm_request",
    "rsvp.reachability_check",
    "rsvp.escalation_nudge",
    "rsvp.promotion",
)
