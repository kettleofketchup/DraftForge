"""
Embed builders for Discord event notifications.

Pure functions that construct embed dicts for the Discord API.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol
from zoneinfo import ZoneInfo

from django.conf import settings

from app.constants import LOGO_URL
from app.models import GameType
from discordbot.payloads import V2_FLAG
from events.constants import (
    SEAT_HOLDING_STATUSES,
    Commitment,
    EventState,
    MaybePlacement,
    RosterPlacement,
    SeatKind,
    SignupCloseMode,
    SignupRank,
)
from events.discord.components import build_announcement_components
from events.internal_client import get_event_signups
from events.signup_windows import (
    accepting_states,
    closes_at,
    rank_lead_minutes,
    rank_opens_at,
    shows_window,
)
from events.signups.gates import self_serve_offered
from telemetry.logging import get_logger

if TYPE_CHECKING:
    from events.models import Event
    from events.schemas import EventSignupSchema, EventTaskSchema

    EmbedEvent = Event | EventTaskSchema

logger = get_logger(__name__)


class _Listed(Protocol):
    display_name: str
    status: str


class _SeatListed(_Listed, Protocol):
    holds_seat: bool | None


SITE_URL = getattr(settings, "SITE_URL", "") or "https://localhost"

# Colors
COLOR_ANNOUNCEMENT = 0x5865F2  # Discord blurple
COLOR_SIGNUP = 0x57F287  # Green
COLOR_REMINDER = 0xFEE75C  # Yellow
COLOR_PROFILE = 0xEB459E  # Fuchsia
COLOR_NEW_EVENT = 0x00B0F4  # Cyan


def _discord_timestamp(dt: datetime, style: str = "F") -> str:
    """Format a datetime as a Discord timestamp. Style: F=full, R=relative, t=time, d=date."""
    return f"<t:{int(dt.timestamp())}:{style}>"


def _event_url(event: "EmbedEvent") -> str:
    if not SITE_URL:
        return ""
    if event.pk is None:
        return f"{SITE_URL}/events"
    return f"{SITE_URL}/events/{event.pk}"


# Signup post status line per event state; open signups need none.
STATE_NOTICES: dict[str, str] = {
    EventState.UPCOMING: "Signups are not open yet.",
    EventState.ROLL_CALL: "Signups are closed. Roll call is under way.",
    EventState.IN_PROGRESS: "Signups are closed. The tournament is under way.",
    EventState.COMPLETED: "This event has finished.",
    EventState.CANCELLED: "This event was cancelled.",
}

LATE_SIGNUP_NOTICES: dict[str, str] = {
    EventState.ROLL_CALL: "Roll call is under way. Late sign-ups join the waitlist.",
    EventState.IN_PROGRESS: "The tournament is under way. Late sign-ups join the waitlist.",
}

_RANK_LABELS: dict[SignupRank, str] = {
    SignupRank.STAFF: "Staff",
    SignupRank.CONTRIBUTOR: "Contributors",
    SignupRank.NORMAL: "Everyone",
}


def state_notice(event: "EmbedEvent") -> str | None:
    """The signup post status line, naming late sign-ups the close mode accepts."""
    if event.state in LATE_SIGNUP_NOTICES and event.state in accepting_states(event):
        return LATE_SIGNUP_NOTICES[event.state]
    return STATE_NOTICES.get(event.state)


def signup_window_lines(event: "EmbedEvent") -> list[str]:
    """Opening times per rank and the close; empty under default settings."""
    if not shows_window(event) or not (
        event.state == EventState.UPCOMING or event.state in accepting_states(event)
    ):
        return []
    lines: list[str] = []
    opens = rank_opens_at(event)
    shown = [
        f"{_RANK_LABELS[rank]} {_discord_timestamp(at, 'f')}"
        for rank, at in opens.items()
        if rank == SignupRank.NORMAL or rank_lead_minutes(event, rank)
    ]
    if len(shown) > 1:
        lines.append(f"**Sign-ups open:** {' · '.join(shown)}")
    closed = closes_at(event)
    if closed is not None:
        lines.append(f"**Sign-ups close:** {_discord_timestamp(closed, 'f')}")
    elif event.signup_close_mode == SignupCloseMode.END:
        lines.append("**Sign-ups close:** when the event ends")
    return lines


DECLINED_STATUSES = {"cancelled", "rejected", "dropped"}
CONFIRMED_STATUSES = {"confirmed", "approved"}


def _shows_tentative(event: "EmbedEvent", tentative: Sequence[object]) -> bool:
    """Waitlist-Maybe events show Maybes on the waitlist; the Maybe field shows only legacy rows."""
    return bool(tentative) or event.maybe_placement != MaybePlacement.FILL_LIST


def _holds_seat(signup: _SeatListed) -> bool:
    if signup.holds_seat is not None:
        return signup.holds_seat
    return signup.status in SEAT_HOLDING_STATUSES


def _seated(signups: Sequence[_SeatListed]) -> list[_SeatListed]:
    return [s for s in signups if _holds_seat(s)]


def _signups_for(
    event: "EmbedEvent", signups: Sequence["EventSignupSchema"] | None
) -> Sequence["EventSignupSchema"]:
    return get_event_signups(event.pk) if signups is None else signups


def _signup_counts(
    event: "EmbedEvent", *, signups: Sequence["EventSignupSchema"] | None = None
) -> tuple[int, int]:
    signups = _signups_for(event, signups)
    active = _seated(signups)
    confirmed = [s for s in signups if s.status == "confirmed"]
    return len(active), len(confirmed)


def _user_list(signups: Sequence[_Listed], max_items: int = 40) -> str:
    """Build a newline-separated list of user display names from signups."""
    lines = []
    for s in signups[:max_items]:
        lines.append(s.display_name)
    remaining = len(signups) - max_items
    if remaining > 0:
        lines.append(f"*and {remaining} more...*")
    return "\n".join(lines) if lines else "*None yet*"


def _user_list_quoted(
    signups: Sequence[_Listed], max_items: int = 40, numbered: bool = True
) -> str:
    """Build a blockquoted numbered list of user display names from signups."""
    lines = []
    for i, s in enumerate(signups[:max_items], 1):
        name = s.display_name
        if numbered:
            lines.append(f"> {i}. {name}")
        else:
            lines.append(f"> {name}")
    remaining = len(signups) - max_items
    if remaining > 0:
        lines.append(f"> *and {remaining} more...*")
    return "\n".join(lines) if lines else "> *—*"


EMBED_FIELD_VALUE_LIMIT = 1024  # Discord per-field char limit


class _IconStrip:
    """Wraps a signup object with an icon prefix prepended to display_name."""

    def __init__(self, s: _Listed, icon: str) -> None:
        self._s = s
        self.display_name = f"{icon} {s.display_name}"
        self.status = s.status


def build_user_list_fields(
    signups: Sequence[_Listed],
    *,
    name: str,
    inline: bool = True,
    max_items: int = 40,
    numbered: bool = False,
) -> list[dict[str, Any]]:
    """Build one or more embed fields for a signup list.

    Returns a list of {name, value, inline} dicts. Splits into a 'cont.' field
    when the joined line set would exceed Discord's 1024-char per-field limit.
    Empty input returns a single field with '*None yet*'.
    """
    if not signups:
        return [{"name": name, "value": "*None yet*", "inline": inline}]

    capped = signups[:max_items]
    remaining = len(signups) - max_items

    lines = []
    for i, s in enumerate(capped, 1):
        line = f"> {i}. {s.display_name}" if numbered else s.display_name
        lines.append(line)
    if remaining > 0:
        lines.append(f"*and {remaining} more...*")

    fields = []
    bucket: list = []
    bucket_len = 0
    for line in lines:
        added = len(line) + (1 if bucket else 0)  # +1 for "\n" separator
        if bucket_len + added > EMBED_FIELD_VALUE_LIMIT:
            fields.append(
                {
                    "name": name if not fields else f"{name} (cont.)",
                    "value": "\n".join(bucket),
                    "inline": inline,
                }
            )
            bucket = [line]
            bucket_len = len(line)
        else:
            bucket.append(line)
            bucket_len += added

    if bucket:
        fields.append(
            {
                "name": name if not fields else f"{name} (cont.)",
                "value": "\n".join(bucket),
                "inline": inline,
            }
        )
    return fields


def build_announcement_embeds(
    event: "EmbedEvent", *, signups: Sequence["EventSignupSchema"] | None = None
) -> list[dict[str, Any]]:
    """Build two embeds for event announcement: info + participants.

    Returns a list of embed dicts (for the Discord API 'embeds' array).
    Embed 1: Event info (title, description, when, max players, link)
    Embed 2: Participants (signed up, declined, tentative)
    """
    title = event.discord_event_title or event.name
    desc = event.discord_event_description or event.description or "No description."

    if event.discord_event_info:
        desc += f"\n\n{event.discord_event_info}"

    # Embed 1: Event info
    info_fields = [
        {
            "name": "When",
            "value": _discord_timestamp(event.scheduled_at, style="f"),
            "inline": True,
        },
        {
            "name": "Max Players",
            "value": str(event.max_players or "Unlimited"),
            "inline": True,
        },
    ]

    url = _event_url(event)
    if url:
        info_fields.append(
            {
                "name": "Event Page",
                "value": f"[View on Site]({url})",
                "inline": True,
            }
        )

    info_embed = {
        "title": title,
        "description": desc,
        "color": COLOR_ANNOUNCEMENT,
        "fields": info_fields,
    }

    # Embed 2: Participants (fetched via public API)
    all_signups = _signups_for(event, signups)

    active = _seated(all_signups)
    count = len(active)
    max_display = str(event.max_players) if event.max_players else "\u221e"

    icon_signups = [
        _IconStrip(s, "\u2705" if s.status in CONFIRMED_STATUSES else "\u23f3")
        for s in active
    ]
    participant_fields = build_user_list_fields(
        icon_signups,
        name=f"\u2705 Signed Up ({count}/{max_display})",
        inline=True,
        numbered=False,
    )

    declined = [s for s in all_signups if s.status in DECLINED_STATUSES]
    participant_fields.append(
        {
            "name": f"\u274c Declined ({len(declined)})",
            "value": _user_list(declined),
            "inline": True,
        }
    )

    tentative = [s for s in all_signups if s.status == "tentative"]
    if _shows_tentative(event, tentative):
        participant_fields.append(
            {
                "name": f"\u2753 Maybe ({len(tentative)})",
                "value": _user_list(tentative),
                "inline": True,
            }
        )

    participants_embed = {
        "color": COLOR_ANNOUNCEMENT,
        "fields": participant_fields,
        "timestamp": event.scheduled_at.isoformat(),
    }

    return [info_embed, participants_embed]


def _fill_line_key(signup: "EventSignupSchema") -> tuple[int, int, str, int, int]:
    """Fill list in line order: fill tier, then line rank, then sign-up time."""
    return (
        signup.fill_tier or 0,
        signup.line_rank if signup.line_rank is not None else 1 << 30,
        signup.signed_up_at or "",
        signup.waitlist_position or 1 << 30,
        signup.id,
    )


WAITLIST_ICON = "\U0001f4cb"
WAITLIST_MAX_LINES = 40
HELD_GROUPS: tuple[tuple[str, str], ...] = (
    (RosterPlacement.AWAITING_SORT, "\u23f3 Awaiting roster"),
    (RosterPlacement.OUT_OF_RANGE, "\U0001f6ab Outside skill range"),
)


def _roster_names(event: "EmbedEvent") -> list[tuple[int, str]]:
    if getattr(event, "pk", None) is None:
        return []
    rosters = getattr(event, "rosters", None)
    if rosters is None:
        return []
    items = rosters.all() if hasattr(rosters, "all") else rosters
    ordered = sorted(items, key=lambda r: (r.order, r.id))
    return [(r.id, r.name) for r in ordered]


def _waitlist_line(signup: "EventSignupSchema", idx: int | None) -> str:
    name = signup.display_name
    notes = [f"tier {signup.fill_tier}"] if signup.fill_tier else []
    if signup.commitment == Commitment.MAYBE:
        notes.append("Maybe")
    if notes:
        name = f"{name} *({', '.join(notes)})*"
    return f"> {idx}. {name}" if idx is not None else f"> {name}"


def _split_field(name: str, lines: list[str]) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []
    bucket: list[str] = []
    size = 0
    for line in lines:
        added = len(line) + (1 if bucket else 0)
        if bucket and size + added > EMBED_FIELD_VALUE_LIMIT:
            fields.append({"name": name, "value": "\n".join(bucket), "inline": True})
            bucket, size = [line], len(line)
        else:
            bucket.append(line)
            size += added
    fields.append({"name": name, "value": "\n".join(bucket), "inline": True})
    for field in fields[1:]:
        field["name"] = f"{name} (cont.)"
    return fields


def build_waitlist_fields(
    event: "EmbedEvent", waitlisted: Sequence["EventSignupSchema"]
) -> list[dict[str, Any]]:
    """Waitlist fields: promotable rows per roster in fill order, held rows last."""
    if not waitlisted:
        return []
    held_keys = {key for key, _ in HELD_GROUPS}
    fill = sorted(
        (s for s in waitlisted if s.placement not in held_keys), key=_fill_line_key
    )
    rosters = _roster_names(event)
    groups: list[tuple[str, list["EventSignupSchema"], bool]] = []
    if len(rosters) > 1:
        first = rosters[0][0]
        for roster_id, roster_name in rosters:
            rows = [s for s in fill if (s.roster or first) == roster_id]
            if rows:
                groups.append(
                    (f"{WAITLIST_ICON} Waitlisted \u00b7 {roster_name}", rows, True)
                )
        known = {roster_id for roster_id, _ in rosters}
        stray = [s for s in fill if (s.roster or first) not in known]
        if stray:
            groups.append((f"{WAITLIST_ICON} Waitlisted", stray, True))
    elif fill:
        groups.append((f"{WAITLIST_ICON} Waitlisted", fill, True))
    for key, label in HELD_GROUPS:
        rows = sorted((s for s in waitlisted if s.placement == key), key=_fill_line_key)
        if rows:
            groups.append((label, rows, False))

    fields: list[dict[str, Any]] = []
    budget = WAITLIST_MAX_LINES
    for label, rows, numbered in groups:
        shown = rows[: max(budget, 0)]
        budget -= len(shown)
        lines = [
            _waitlist_line(s, i if numbered else None) for i, s in enumerate(shown, 1)
        ]
        if len(rows) > len(shown):
            lines.append(f"> *and {len(rows) - len(shown)} more...*")
        fields.extend(_split_field(f"{label} ({len(rows)})", lines))
    return fields


SEAT_KIND_LABELS: dict[str, str] = {
    SeatKind.RESERVED: "Reserved",
    SeatKind.CAPTAIN: "Captain",
    SeatKind.PRIORITY: "Priority",
    SeatKind.HELD: "Held",
}
OPEN_SEATS_HEADING = "\U0001f39f\ufe0f Open staff seats"
HELD_SEATS_HEADING = "\U0001f512 Held seats"


class _SeatRow:
    """ORM seats name the occupant ``signup_id``; API seats name it ``signup``."""

    def __init__(self, kind: str, label: str, signup: int | None, seat_id: int) -> None:
        self.kind, self.label, self.signup, self.id = kind, label, signup, seat_id

    @classmethod
    def of(cls, seat: Any) -> "_SeatRow":
        signup = getattr(seat, "signup_id", None)
        if signup is None and isinstance(getattr(seat, "signup", None), int):
            signup = seat.signup
        return cls(str(seat.kind), seat.label, signup, seat.id)


def special_seats(event: "EmbedEvent") -> list[tuple[str, _SeatRow]]:
    """(roster name, seat) for every special seat; the name only with 2+ rosters."""
    if getattr(event, "pk", None) is None:
        return []
    rosters = getattr(event, "rosters", None)
    if rosters is None:
        return []
    items = list(rosters.all() if hasattr(rosters, "all") else rosters)
    items.sort(key=lambda r: (r.order, r.id))
    named = len(items) > 1
    out: list[tuple[str, _SeatRow]] = []
    for roster in items:
        seats = roster.seats.all() if hasattr(roster.seats, "all") else roster.seats
        for seat in sorted(seats, key=lambda seat: seat.id):
            out.append((roster.name if named else "", _SeatRow.of(seat)))
    return out


def _seat_name(seat: _SeatRow) -> str:
    return seat.label or SEAT_KIND_LABELS.get(seat.kind, seat.kind.title())


def build_open_seat_fields(
    seats: Sequence[tuple[str, _SeatRow]],
) -> list[dict[str, Any]]:
    """Empty special seats: staff seats and held seats in their own fields."""
    groups: list[tuple[str, list[str]]] = [
        (OPEN_SEATS_HEADING, []),
        (HELD_SEATS_HEADING, []),
    ]
    for roster_name, seat in seats:
        if seat.signup:
            continue
        line = f"> {_seat_name(seat)}"
        if roster_name:
            line = f"{line} \u00b7 {roster_name}"
        groups[1 if seat.kind == SeatKind.HELD else 0][1].append(line)
    fields: list[dict[str, Any]] = []
    for heading, lines in groups:
        if lines:
            fields.extend(_split_field(f"{heading} ({len(lines)})", lines))
    return fields


def build_announcement_embed(event: "EmbedEvent") -> dict[str, Any]:
    """Backward-compatible single embed (returns first embed only).

    Use build_announcement_embeds() for the full two-embed layout.
    """
    embeds = build_announcement_embeds(event)
    # Merge into single embed for callers that expect one dict
    combined = embeds[0].copy()
    combined["fields"] = embeds[0]["fields"] + embeds[1]["fields"]
    combined["timestamp"] = embeds[1].get("timestamp")
    return combined


def build_announcement_v2(
    event: "EmbedEvent", *, signups: Sequence["EventSignupSchema"] | None = None
) -> dict[str, Any]:
    """Build embed + components payload for event announcement.

    Returns dict with 'embed' (single embed dict) and 'components' (action rows).
    The embed has: logo thumbnail, title, a status line for any state but
    open signups, description, event details row,
    signup/declined/tentative row, and event page link.
    """
    title = event.discord_event_title or event.name
    desc = event.discord_event_description or event.description or "No description."

    if event.discord_event_info:
        desc += f"\n\n{event.discord_event_info}"

    window = signup_window_lines(event)
    if window:
        desc = "\n".join(window) + f"\n\n{desc}"
    notice = state_notice(event)
    if notice:
        desc = f"**{notice}**\n\n{desc}"

    # Line 1: Discord date timestamp (renders as "March 20, 2026" in user's locale)
    # Line 2: Discord time timestamp + event timezone time in parentheses
    tz = ZoneInfo(event.timezone) if event.timezone else None
    local_dt = event.scheduled_at.astimezone(tz) if tz else event.scheduled_at
    tz_time = local_dt.strftime("%-I:%M %p %Z")  # "6:00 PM EST"

    date_line = local_dt.strftime("%A, %B %-d")  # "Friday, March 20"
    when_value = f"{date_line}\n> {_discord_timestamp(event.scheduled_at, style='t')} ({tz_time})"

    # Top row: When | Max Players | Event Page (all inline)
    fields = [
        {
            "name": "When",
            "value": when_value,
            "inline": True,
        },
        {
            "name": "Max Players",
            "value": str(event.max_players or "Unlimited"),
            "inline": True,
        },
    ]

    url = _event_url(event)
    if url:
        fields.append(
            {
                "name": "Event Page",
                "value": f"[View on Site]({url})",
                "inline": True,
            }
        )

    # Force row break — signup fields go on their own row
    fields.append({"name": "\u200b", "value": "\u200b", "inline": False})

    # Signup lists (fetched via public API, typed as EventSignupSchema)
    all_signups = _signups_for(event, signups)

    # Signed Up
    active = _seated(all_signups)
    count = len(active)
    max_display = str(event.max_players) if event.max_players else "\u221e"

    seats = special_seats(event)
    seat_tags = {
        seat.signup: _seat_name(seat) for _roster, seat in seats if seat.signup
    }

    class _PendingStrip:
        """Wraps signup with blockquote + pending suffix for non-confirmed."""

        def __init__(self, s: _Listed, idx: int) -> None:
            self.status = s.status
            name = s.display_name
            tag = seat_tags.get(getattr(s, "id", None))
            if tag:
                name = f"{name} \u00b7 {tag}"
            if s.status in CONFIRMED_STATUSES:
                self.display_name = f"> {idx}. {name}"
            else:
                self.display_name = f"> {idx}. *{name} (pending)*"

    pending_signups = [_PendingStrip(s, i) for i, s in enumerate(active, 1)]
    for field in build_user_list_fields(
        pending_signups,
        name=f"\u2705 Signed Up ({count}/{max_display})",
        inline=True,
        numbered=False,
    ):
        fields.append(field)
    fields.extend(build_open_seat_fields(seats))

    # Declined
    declined = [s for s in all_signups if s.status in DECLINED_STATUSES]
    fields.append(
        {
            "name": f"\u274c Declined ({len(declined)})",
            "value": _user_list_quoted(declined),
            "inline": True,
        }
    )

    # Maybe
    tentative = [s for s in all_signups if s.status == "tentative"]
    if _shows_tentative(event, tentative):
        fields.append(
            {
                "name": f"\u2753 Maybe ({len(tentative)})",
                "value": _user_list_quoted(tentative),
                "inline": True,
            }
        )

    waitlisted = [s for s in all_signups if s.status == "waitlisted"]
    fields.extend(build_waitlist_fields(event, waitlisted))

    event_url = _event_url(event)

    # Embed 1: Title + description + logo thumbnail
    title_embed = {
        "author": {
            "name": "DraftForge",
            "icon_url": LOGO_URL,
            "url": event_url,
        },
        "title": title,
        "description": desc,
        "color": COLOR_ANNOUNCEMENT,
        "thumbnail": {"url": LOGO_URL},
    }

    # Embed 2: Full-width fields + timestamp
    content_embed = {
        "color": COLOR_ANNOUNCEMENT,
        "fields": fields,
        "timestamp": event.scheduled_at.isoformat(),
    }

    components = build_announcement_components(event)

    # Role mentions — go in message content, not in embeds
    signup_role_ids = getattr(event, "discord_signup_role_ids", None) or []
    content = ""
    allowed_mentions = None
    if signup_role_ids:
        mentions = " ".join(f"<@&{rid}>" for rid in signup_role_ids)
        content = mentions
        allowed_mentions = {"roles": [str(rid) for rid in signup_role_ids]}

    result = {"embeds": [title_embed, content_embed], "components": components}
    if content:
        result["content"] = content
    if allowed_mentions:
        result["allowed_mentions"] = allowed_mentions
    return result


def build_announcement_notice(
    event: "EmbedEvent", signup_link: str | None = None
) -> dict[str, Any]:
    """Build a lightweight announcement embed that links to the signup post.

    Posted to the announcement channel to notify users about a new event.
    Not updated — just a one-time heads up.
    """
    title = event.discord_event_title or event.name

    tz = ZoneInfo(event.timezone) if event.timezone else None
    local_dt = event.scheduled_at.astimezone(tz) if tz else event.scheduled_at
    date_line = local_dt.strftime("%A, %B %-d")
    time_line = local_dt.strftime("%-I:%M %p %Z")

    desc = "A new event is coming up!\n\n"
    desc += f"**When:** {date_line} at {time_line}\n"
    desc += f"**Max Players:** {event.max_players or 'Unlimited'}\n"

    if signup_link:
        desc += f"\n\U0001f449 **[Sign up here!]({signup_link})**"

    url = _event_url(event)
    if url:
        desc += f"\n[View on site]({url})"

    event_url = _event_url(event)

    embed = {
        "author": {
            "name": "DraftForge",
            "icon_url": LOGO_URL,
            "url": event_url or signup_link or "",
        },
        "title": f"\U0001f4e2 {title}",
        "description": desc,
        "color": COLOR_ANNOUNCEMENT,
        "thumbnail": {"url": LOGO_URL},
        "timestamp": event.scheduled_at.isoformat(),
    }

    # Role mentions for announcement
    announcement_role_ids = getattr(event, "discord_announcement_role_ids", None) or []
    result = {"embed": embed}
    if announcement_role_ids:
        mentions = " ".join(f"<@&{rid}>" for rid in announcement_role_ids)
        result["content"] = mentions
        result["allowed_mentions"] = {
            "roles": [str(rid) for rid in announcement_role_ids]
        }
    return result


def build_signup_update_embed(event: "EmbedEvent") -> dict[str, Any]:
    active, confirmed = _signup_counts(event)
    max_display = str(event.max_players) if event.max_players else "\u221e"
    return {
        "title": f"\U0001f4cb {event.name} \u2014 Signups",
        "description": f"Players: **{active}/{max_display}**",
        "color": COLOR_SIGNUP,
        "fields": [
            {"name": "Signed Up", "value": str(active), "inline": True},
            {"name": "Confirmed", "value": str(confirmed), "inline": True},
        ],
    }


def build_new_event_embed(event: "EmbedEvent") -> dict[str, Any]:
    """Posted to the new-event channel (announcement channel when blank)."""
    desc = f"A new event has been created for **{event.organization.name}**!"
    if url := _event_url(event):
        desc += f"\n\n[Sign Up]({url})"

    tz = ZoneInfo(event.timezone) if getattr(event, "timezone", None) else None
    local_dt = event.scheduled_at.astimezone(tz) if tz else event.scheduled_at
    tz_time = local_dt.strftime("%-I:%M %p %Z")

    return {
        "title": f"\U0001f195 {event.name}",
        "description": desc,
        "color": COLOR_NEW_EVENT,
        "fields": [
            {
                "name": "When",
                "value": f"{_discord_timestamp(event.scheduled_at)} ({tz_time})",
                "inline": True,
            },
        ],
    }


def _build_reminder_embed(
    event: "EmbedEvent",
    title: str,
    description: str,
    color: int,
    extra_fields: list[dict[str, Any]] | None = None,
    include_buttons: bool = False,
    *,
    signups: Sequence["EventSignupSchema"] | None = None,
) -> dict[str, Any]:
    """Shared layout for all reminder embeds — matches announcement style.

    Includes: branding (org name + logo), event time, signup count, event page
    link, and optional extra fields.

    Returns dict with 'embed' key always, plus 'components' if include_buttons=True.
    For backwards compat, also has 'title'/'description'/'color' at top level.
    """

    url = _event_url(event)
    active, _confirmed = _signup_counts(event, signups=signups)
    max_display = str(event.max_players) if event.max_players else "\u221e"

    tz = ZoneInfo(event.timezone) if getattr(event, "timezone", None) else None
    local_dt = event.scheduled_at.astimezone(tz) if tz else event.scheduled_at
    tz_time = local_dt.strftime("%-I:%M %p %Z")  # "6:00 PM EST"

    fields = [
        {
            "name": "When",
            "value": f"{_discord_timestamp(event.scheduled_at, style='F')}\n{_discord_timestamp(event.scheduled_at, style='R')} ({tz_time})",
            "inline": True,
        },
        {
            "name": "Signups",
            "value": f"**{active}/{max_display}** players",
            "inline": True,
        },
    ]

    if url:
        fields.append(
            {"name": "Event Page", "value": f"[View & Sign Up]({url})", "inline": True}
        )

    if extra_fields:
        fields.extend(extra_fields)

    embed = {
        "title": title[:256],
        "description": description,
        "color": color,
        "fields": fields,
        "thumbnail": {"url": LOGO_URL},
        "timestamp": event.scheduled_at.isoformat(),
    }

    if hasattr(event, "organization") and event.organization:
        embed["author"] = {"name": event.organization.name}
        if hasattr(event.organization, "logo") and event.organization.logo:
            embed["author"]["icon_url"] = event.organization.logo

    # Build components (buttons) if requested
    components = []
    if include_buttons:
        row = {"type": 1, "components": []}

        # Sign Up button
        row["components"].append(
            {
                "type": 2,
                "style": 3,  # Success (green)
                "label": "Sign Up",
                "custom_id": f"event_signup:{event.pk}",
                "emoji": {"name": "\u2705"},
            }
        )

        # View Event link button
        if url:
            row["components"].append(
                {
                    "type": 2,
                    "style": 5,  # Link
                    "label": "View Event",
                    "url": url,
                    "emoji": {"name": "\U0001f310"},
                }
            )

        components.append(row)

    result = {
        # Legacy keys for sync_send_embed (title/description/color)
        "title": embed["title"],
        "description": embed["description"],
        "color": embed["color"],
        "fields": embed.get("fields"),
        # Full embed for send_to_configured_channel
        "embed": embed,
        "components": components,
    }
    return result


def build_signup_reminder_embed(
    event: "EmbedEvent", *, signups: Sequence["EventSignupSchema"] | None = None
) -> dict[str, Any]:
    signups = _signups_for(event, signups)
    active, _confirmed = _signup_counts(event, signups=signups)
    max_display = str(event.max_players) if event.max_players else "\u221e"
    desc = event.description or ""
    if desc:
        desc = desc[:200] + ("\u2026" if len(desc) > 200 else "")
        desc += "\n\n"
    desc += f"Don't forget to sign up! Currently **{active}/{max_display}** players."
    return _build_reminder_embed(
        event,
        title=f"\u23f0 {event.name} \u2014 Signup Reminder",
        description=desc,
        color=COLOR_REMINDER,
        include_buttons=True,
        signups=signups,
    )


def build_attendance_reminder_embed(
    event: "EmbedEvent", *, signups: Sequence["EventSignupSchema"] | None = None
) -> dict[str, Any]:
    return _build_reminder_embed(
        event,
        title=f"\u270b {event.name} \u2014 Confirm Attendance",
        description="The event is coming up! Please confirm your attendance by reacting to the signup post.",
        color=COLOR_REMINDER,
        include_buttons=True,
        signups=signups,
    )


def _profile_requirements(event: "EmbedEvent") -> list[str]:
    is_dota = event.game_type == GameType.DOTA2
    requirements: list[str] = []
    if event.steam_id_required:
        requirements.append("Dota 2 Friend ID" if is_dota else "Steam Friend ID")
    if event.require_mmr_verified and is_dota:
        requirements.append("Verified MMR")
    if event.require_profile_complete:
        requirements.append("Complete profile")
    return requirements


def build_profile_reminder_embed(
    event: "EmbedEvent", *, signups: Sequence["EventSignupSchema"] | None = None
) -> dict[str, Any]:
    requirements = _profile_requirements(event)
    req_text = ", ".join(requirements) if requirements else "a complete profile"
    return _build_reminder_embed(
        event,
        title=f"\U0001f464 {event.name} \u2014 Complete Your Profile",
        description=f"Please make sure you have: {req_text}",
        color=COLOR_PROFILE,
        include_buttons=True,
        signups=signups,
    )


def build_subscriber_dm_embed(
    event: "EmbedEvent", *, signups: Sequence["EventSignupSchema"] | None = None
) -> dict[str, Any]:
    """Build DM embed for subscriber pre-event notification.

    Works with both Django model instances and Pydantic EventTaskSchema.
    """
    desc = f"**{event.name}** is starting soon!"
    if event.description:
        desc += f"\n\n{event.description[:200]}"

    return _build_reminder_embed(
        event,
        title=f"\U0001f514 Event Reminder: {event.name}",
        description=desc,
        color=COLOR_REMINDER,
        include_buttons=True,
        signups=signups,
    )


def build_subscriber_dm_v2(event: "EmbedEvent", *, signup_count: int) -> dict[str, Any]:
    """Render a subscriber reminder from the same seat count shown on the event."""
    section_text = f"## 🔔 Event Reminder: {event.name}\n{event.organization.name}"
    description = event.description[:200]
    notice = state_notice(event)
    if notice:
        description = f"{description}\n\n{notice}".strip()
    tz = ZoneInfo(event.timezone) if event.timezone else None
    local_dt = event.scheduled_at.astimezone(tz) if tz else event.scheduled_at
    details = (
        f"**When:** {_discord_timestamp(event.scheduled_at)} "
        f"({_discord_timestamp(event.scheduled_at, 'R')}, {local_dt:%-I:%M %p %Z})\n"
        f"**Signed up:** {signup_count}/{event.max_players or '∞'} players"
    )
    buttons = []
    if self_serve_offered(event):
        buttons.append(
            {
                "type": 2,
                "style": 3,
                "label": "Sign Up",
                "custom_id": f"event_signup:{event.pk}",
                "emoji": {"name": "✅"},
            }
        )
    if url := _event_url(event):
        buttons.append(
            {
                "type": 2,
                "style": 5,
                "label": "View Event",
                "url": url,
                "emoji": {"name": "🌐"},
            }
        )
    return {
        "flags": V2_FLAG,
        "allowed_mentions": {"parse": []},
        "components": [
            {
                "type": 17,
                "accent_color": COLOR_REMINDER,
                "components": [
                    {
                        "type": 9,
                        "components": [{"type": 10, "content": section_text}],
                        "accessory": {
                            "type": 11,
                            "media": {"url": event.organization.logo or LOGO_URL},
                        },
                    },
                    *([{"type": 10, "content": description}] if description else []),
                    {"type": 10, "content": details},
                    *([{"type": 1, "components": buttons}] if buttons else []),
                ],
            }
        ],
    }


def build_scheduled_event_payload(event: "EmbedEvent") -> dict[str, Any]:
    title = event.discord_event_title or event.name
    description = event.discord_event_description or event.description or ""
    return {
        "name": title,
        "description": description[:1000],
        "scheduled_start_time": event.scheduled_at.isoformat(),
        "scheduled_end_time": (
            event.ends_at or event.scheduled_at + timedelta(hours=3)
        ).isoformat(),
        "privacy_level": 2,
        "entity_type": 3,
        "entity_metadata": {"location": "DraftForge"},
    }


def build_scheduled_event_sync_payload(
    event: "EmbedEvent", active: int, confirmed: int
) -> dict[str, Any]:
    return {
        "description": (
            f"{event.description or ''}\n\n"
            f"Signups: {active}/{event.max_players or '∞'} | Confirmed: {confirmed}"
        ),
    }
