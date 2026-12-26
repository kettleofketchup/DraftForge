"""Signup-time member message text, rendered where the event is loaded."""

from django.conf import settings

from events.constants import SignupStatus
from events.models import Event
from events.models.config import RollCallMode
from events.ready_check_core import effective_mode
from notifications.registry import MessageKey

MANDATORY_READY_DM = (
    "📋 Confirmation is mandatory for this event. You'll get one DM with a "
    "Ready button directly before teams are made: press it to keep your spot."
)
MANDATORY_STAFF_CHECK = (
    "📋 Confirmation is mandatory for this event. Staff will check you in "
    "directly before teams are made."
)


def uses_reachability_check(event: Event) -> bool:
    """The event's ready check DMs each member a Ready button."""
    return effective_mode(event) == RollCallMode.AUTOMATIC


def reachability_check(event: Event) -> str | None:
    """The mandatory-confirmation line for a signup message, or None."""
    if not (event.roll_call_enabled and event.ready_check_notify_on_signup):
        return None
    if uses_reachability_check(event):
        return MANDATORY_READY_DM
    return MANDATORY_STAFF_CHECK


def signup_message_key(event: Event, *, signed_up: bool) -> MessageKey:
    if signed_up and uses_reachability_check(event):
        return MessageKey.RSVP_REACHABILITY_CHECK
    return MessageKey.RSVP_SIGNUP_RECEIPT


def event_url(event: Event) -> str:
    return f"{settings.SITE_URL.rstrip('/')}/events/{event.pk}"


def signup_receipt(event: Event, status: str, *, maybe: bool = False) -> str:
    """The DM a member gets after signing up on the web."""
    if status == SignupStatus.TENTATIVE:
        text = f"❓ You're signed up as a Maybe for **{event.name}**."
    elif maybe:
        text = (
            f"❓ You're signed up as a Maybe for **{event.name}** and on the waitlist."
        )
    elif status == SignupStatus.PENDING_APPROVAL:
        text = f"✅ Your RSVP for **{event.name}** is pending staff approval."
    else:
        text = f"✅ You're signed up for **{event.name}**. Status: **{status}**"
    note = None if status == SignupStatus.TENTATIVE else reachability_check(event)
    lines = [text, *([note] if note else []), event_url(event)]
    return "\n".join(lines)


def on_behalf_receipt(event: Event, status: str, actor_name: str) -> str:
    """The DM a member gets when another member signed them up."""
    if status == SignupStatus.PENDING_APPROVAL:
        text = (
            f"✅ **{actor_name}** signed you up for **{event.name}**. "
            "Your RSVP is pending staff approval."
        )
    else:
        text = (
            f"✅ **{actor_name}** signed you up for **{event.name}**. "
            f"Status: **{status}**"
        )
    note = reachability_check(event)
    lines = [
        text,
        *([note] if note else []),
        "Can't make it? Withdraw on the event page.",
        event_url(event),
    ]
    return "\n".join(lines)
