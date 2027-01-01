from datetime import timedelta
from typing import Final

from django.db import models

# Days a staff validation of a member's skill proof stays current.
PROOF_MAX_AGE_DAYS_DEFAULT: Final[int] = 30
PROOF_MAX_AGE_DAYS_MAX: Final[int] = 365

# sync_discord_events only reconciles events starting within this window.
DISCORD_SYNC_HORIZON: Final[timedelta] = timedelta(days=30)


class EventState(models.TextChoices):
    UPCOMING = "upcoming", "Upcoming"
    SIGNUPS_OPEN = "signups_open", "Signups Open"
    ROLL_CALL = "roll_call", "Roll Call"
    IN_PROGRESS = "in_progress", "In Progress"
    COMPLETED = "completed", "Completed"
    CANCELLED = "cancelled", "Cancelled"


EVENT_STATE_TRANSITIONS = {
    EventState.UPCOMING: [EventState.SIGNUPS_OPEN, EventState.CANCELLED],
    EventState.SIGNUPS_OPEN: [
        EventState.ROLL_CALL,
        EventState.IN_PROGRESS,
        EventState.CANCELLED,
    ],
    EventState.ROLL_CALL: [
        EventState.SIGNUPS_OPEN,
        EventState.IN_PROGRESS,
        EventState.COMPLETED,
        EventState.CANCELLED,
    ],
    EventState.IN_PROGRESS: [EventState.COMPLETED],
    EventState.COMPLETED: [],
    EventState.CANCELLED: [],
}

# Restarting a tournament may also pull a running event back to signups.
EVENT_RESTART_TRANSITIONS = {
    **EVENT_STATE_TRANSITIONS,
    EventState.IN_PROGRESS: [EventState.COMPLETED, EventState.SIGNUPS_OPEN],
}

# Closed events reopen only via events.reopen.reopen_event, which revokes staff points.
EVENT_REOPEN_TRANSITIONS = {
    EventState.COMPLETED: [EventState.SIGNUPS_OPEN],
    EventState.CANCELLED: [EventState.SIGNUPS_OPEN],
}


class SignupStatus(models.TextChoices):
    RSVP = "rsvp", "RSVP"
    PENDING_APPROVAL = "pending_approval", "Pending Approval"
    APPROVED = "approved", "Approved"
    CONFIRMED = "confirmed", "Confirmed"
    WAITLISTED = "waitlisted", "Waitlisted"
    TENTATIVE = "tentative", "Tentative"
    REJECTED = "rejected", "Rejected"
    CANCELLED = "cancelled", "Cancelled"
    DROPPED = "dropped", "Dropped"


SEAT_HOLDING_STATUSES: frozenset[str] = frozenset(
    {
        SignupStatus.RSVP,
        SignupStatus.PENDING_APPROVAL,
        SignupStatus.APPROVED,
        SignupStatus.CONFIRMED,
    }
)

# Signup statuses that can put a player in the event's tournament.
# An allow-list, so DROPPED is excluded on purpose.
REGISTERED_SIGNUP_STATUSES: tuple[str, ...] = (
    SignupStatus.APPROVED,
    SignupStatus.CONFIRMED,
)

# Signups whose stored unmet_requirements follow profile changes.
UNMET_TRACKED_STATUSES: frozenset[str] = frozenset(
    {
        SignupStatus.RSVP,
        SignupStatus.PENDING_APPROVAL,
        SignupStatus.WAITLISTED,
    }
)


class RosterPlacement(models.TextChoices):
    MAIN = "main", "Main list"
    FILL = "fill", "Fill list"
    AWAITING_SORT = "awaiting_sort", "Awaiting sort"
    OUT_OF_RANGE = "out_of_range", "Out of range"
    NONE = "none", "Not placed"


class SeatKind(models.TextChoices):
    RESERVED = "reserved", "Reserved"
    HELD = "held", "Held"
    CAPTAIN = "captain", "Captain"
    PRIORITY = "priority", "Priority"


class SeatFillMode(models.TextChoices):
    STAFF_GRANT = "staff_grant", "Staff grant"
    AUTO_ROLE = "auto_role", "Automatic by role"


class MaybePlacement(models.TextChoices):
    SEPARATE = "separate", "Separate list"
    FILL_LIST = "fill_list", "On the fill list"


class MultiRosterFit(models.TextChoices):
    AWAITING_SORT = "awaiting_sort", "Hold for staff to sort"
    FIRST_ROSTER = "first_roster", "First fitting roster"


class PreCullPromotion(models.TextChoices):
    LINE_ORDER = "line_order", "Line order"
    MAIN_TIER0_ONLY = "main_tier0_only", "Main RSVPs on tier 0 only"


DEFAULT_ROSTER_KEY: Final = "main"
DEFAULT_ROSTER_NAME: Final = "Main"


class SignupOpenMode(models.TextChoices):
    MANUAL = "manual", "Manual"
    IMMEDIATE = "immediate", "Immediately"
    SCHEDULED = "scheduled", "Hours before start"


class SignupCloseMode(models.TextChoices):
    ROLL_CALL = "roll_call", "When roll call starts"
    START = "start", "At the scheduled start"
    END = "end", "When the event ends"


class SignupRank(models.TextChoices):
    STAFF = "staff", "Staff"
    CONTRIBUTOR = "contributor", "Contributor"
    NORMAL = "normal", "Everyone"


MAX_SIGNUP_LEAD_MINUTES: Final = 30 * 24 * 60


class StaffReasonPolicy(models.TextChoices):
    OPTIONAL = "optional", "Optional"
    PLACEMENTS = "placements", "Required for placements"
    ALL_STAFF_CHANGES = "all_staff_changes", "Required for every staff change"


class SignupType(models.TextChoices):
    USER = "user", "User"
    TEAM = "team", "Team"


class RepeatFrequency(models.TextChoices):
    DAILY = "daily", "Daily"
    WEEKLY = "weekly", "Weekly"
    EVERY_TWO_WEEKS = "every_two_weeks", "Every Two Weeks"
    MONTHLY = "monthly", "Monthly"


class MembershipRequirement(models.TextChoices):
    NONE = "none", "Anyone"
    ORG_MEMBER = "org_member", "Organization members"
    DISCORD_GUILD = "discord_guild", "Members of the organization's Discord server"
    DISCORD_ROLE = "discord_role", "Holders of a Discord role"


class Commitment(models.TextChoices):
    MAIN = "main", "Main"
    MAYBE = "maybe", "Maybe"


class RestrictedMemberPolicy(models.TextChoices):
    IGNORE = "ignore", "Ignore restrictions"
    MAYBE_ONLY = "maybe_only", "Maybe only"
    BLOCK = "block", "Block signups"


class StartMentionScope(models.TextChoices):
    MAIN = "main", "Main list"
    ALL_ACTIVE = "all_active", "All active signups"


class RsvpClass(models.TextChoices):
    STANDARD = "standard", "Standard"


class ActorRole(models.TextChoices):
    MEMBER = "member"
    STAFF = "staff"
    SYSTEM = "system"


class SignupMeans(models.TextChoices):
    WEB = "web"
    DISCORD_BUTTON = "discord_button"
    DISCORD_REACTION = "discord_reaction"
    DISCORD_VOICE = "discord_voice"
    SYSTEM = "system"


class VoicePresenceSource(models.TextChoices):
    FEED = "feed"
    MANUAL = "manual"


LINE_EXCLUDED_STATUSES: frozenset[str] = frozenset(
    {SignupStatus.CANCELLED, SignupStatus.REJECTED, SignupStatus.DROPPED}
)


class SignupAction(models.TextChoices):
    BACKFILLED = "backfilled"
    SIGNED_UP = "signed_up"
    RESIGNED_UP = "resigned_up"
    SWITCHED_COMMITMENT = "switched_commitment"
    APPROVED = "approved"
    CONFIRMED = "confirmed"
    UNCONFIRMED = "unconfirmed"
    REJECTED = "rejected"
    WITHDREW = "withdrew"
    DECLINED = "declined"
    WAITLISTED = "waitlisted"
    PROMOTED = "promoted"
    DEMOTED = "demoted"
    REINSTATED = "reinstated"
    VOIDED_WITHDRAWAL = "voided_withdrawal"
    TRANSFERRED_OUT = "transferred_out"
    TRANSFERRED_IN = "transferred_in"
    SWAPPED = "swapped"
    STAFF_ADDED = "staff_added"
    ACCOUNT_MERGED = "account_merged"
    MOVED_EVENT = "moved_event"
    EVENT_CANCELLED = "event_cancelled"
    DROPPED = "dropped"
    READY_CHECK_ASKED = "ready_check_asked"
    READY_CHECK_NUDGED = "ready_check_nudged"
    READY_CHECK_HELD = "ready_check_held"
    READY_CHECK_KEPT = "ready_check_kept"
    READY_CHECK_WITHDRAWN = "ready_check_withdrawn"
    READY_CHECK_TRANSITION = "ready_check_transition"
    VOICE_PRESENCE_SET = "voice_presence_set"
    SEAT_GRANTED = "seat_granted"
    SEAT_RELEASED = "seat_released"
    STAFF_PLACED = "staff_placed"
