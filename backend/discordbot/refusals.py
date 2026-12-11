"""Private Discord rendering of signup refusal and pending-approval reasons.

Pure: input is the backend's wire payload, never an ORM object. Every
displayed string is escaped, buttons only link to the configured site or
Discord, and the embed stays inside Discord's size limits.
"""

import re
from collections.abc import Sequence
from urllib.parse import urlsplit

import discord
from discord.utils import escape_markdown, escape_mentions
from django.conf import settings

from events.eligibility_contract.reasons import ReasonCode
from events.eligibility_contract.schemas import (
    EventPresentation,
    FixActionPayload,
    ReasonPayload,
)

REFUSAL_TITLE = "We couldn't sign you up"
PENDING_TITLE = "Your RSVP is pending staff approval"

MAX_FIELDS = 25
MAX_FIELD_NAME = 256
MAX_FIELD_VALUE = 1024
MAX_TITLE = 256
MAX_TOTAL = 6000
MAX_BUTTONS = 25
MAX_BUTTON_LABEL = 80

_SNOWFLAKE = re.compile(r"[0-9]{17,20}")
_DISCORD_CHANNEL_PATH = re.compile(
    r"/channels/[0-9]{17,20}(/[0-9]{17,20}(/[0-9]{17,20})?)?"
)
_DISCORD_INVITE = re.compile(r"(discord\.gg|discord\.com/invite)/[A-Za-z0-9-]{2,32}/?")
_DEFAULT_LABELS: dict[str, str] = {
    "update_profile": "Update your profile",
    "link_steam": "Add your Steam ID",
    "open_ticket": "Open help channel",
    "contact_host": "Ask an event host",
    "view_event": "Manage your RSVP",
    "join_org": "Join the organization",
    "sign_up_in_discord": "Sign up from Discord",
    "log_in": "Log in with Discord",
}


def _clip(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _safe(value: str) -> str:
    text = escape_mentions(escape_markdown(value))
    return re.sub(r"<([@#:/])", "<\u200b\\1", text)


def _snowflake(value: str | None) -> str | None:
    return value if value and _SNOWFLAKE.fullmatch(value) else None


def safe_url(url: str | None) -> str | None:
    """Only the configured site's HTTPS origin, Discord deep links and invites."""
    if not url:
        return None
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.username or parts.password:
        return None
    site = urlsplit(settings.SITE_URL)
    if site.scheme == "https" and parts.netloc == site.netloc:
        return url
    if parts.netloc == "discord.com" and _DISCORD_CHANNEL_PATH.fullmatch(parts.path):
        return url
    if not parts.query and _DISCORD_INVITE.fullmatch(parts.netloc + parts.path):
        return url
    return None


def _label(fix: FixActionPayload) -> str:
    return fix.label or _DEFAULT_LABELS.get(fix.kind, "Get help")


def _guidance(fix: FixActionPayload) -> str | None:
    label = _safe(_label(fix))
    if fix.kind == "open_ticket":
        channel = _snowflake(fix.channel_id)
        return f"{label}: ask for help in <#{channel}>." if channel else label
    if fix.kind == "contact_host":
        user = _snowflake(fix.discord_user_id)
        return f"Or ask <@{user}>." if user else f"Or: {label}."
    if fix.kind == "wait_until" and fix.available_at is not None:
        return f"Signups open <t:{int(fix.available_at.timestamp())}:R>."
    if fix.kind in _DEFAULT_LABELS:
        return label
    return None


def _name(reason: ReasonPayload) -> str:
    if reason.code in ReasonCode.values:
        return str(ReasonCode(reason.code).label)
    return "Requirement not met"


def _field(reason: ReasonPayload) -> tuple[str, str]:
    lines = [_safe(reason.message)]
    lines += [g for fix in reason.fixes if (g := _guidance(fix))]
    return (
        _clip(_safe(_name(reason)), MAX_FIELD_NAME),
        _clip("\n".join(lines), MAX_FIELD_VALUE),
    )


def _overflow(count: int, event: EventPresentation) -> tuple[str, str]:
    link = safe_url(event.url)
    where = (
        f"See every requirement on the event page: {link}"
        if link
        else ("See every requirement on the event page.")
    )
    return f"…and {count} more", where


def _embed(
    title: str, reasons: Sequence[ReasonPayload], event: EventPresentation
) -> discord.Embed:
    embed = discord.Embed(
        title=title,
        description=_clip(_safe(event.title), MAX_TITLE),
        colour=discord.Colour.orange(),
    )
    fields = [_field(reason) for reason in reasons]
    budget = MAX_TOTAL - len(title) - len(embed.description or "")
    kept: list[tuple[str, str]] = []
    for index, (name, value) in enumerate(fields):
        remaining = len(fields) - index
        reserve = 0 if remaining == 1 else sum(map(len, _overflow(remaining, event)))
        room_for_field = len(kept) < MAX_FIELDS - (0 if remaining == 1 else 1)
        if not room_for_field or len(name) + len(value) + reserve > budget:
            kept.append(_overflow(remaining, event))
            break
        kept.append((name, value))
        budget -= len(name) + len(value)
    for name, value in kept:
        embed.add_field(name=name, value=value, inline=False)
    return embed


def build_refusal_embed(
    reasons: Sequence[ReasonPayload], event: EventPresentation
) -> discord.Embed:
    return _embed(REFUSAL_TITLE, reasons, event)


def build_pending_embed(
    reasons: Sequence[ReasonPayload], event: EventPresentation
) -> discord.Embed:
    return _embed(PENDING_TITLE, reasons, event)


def build_fix_view(
    reasons: Sequence[ReasonPayload], event: EventPresentation
) -> discord.ui.View:
    """Link buttons for each distinct allowed destination, then the event."""
    links: dict[str, str] = {}
    for reason in reasons:
        for fix in reason.fixes:
            url = safe_url(fix.url)
            if url and url not in links:
                links[url] = _label(fix)
    if (event_url := safe_url(event.url)) and event_url not in links:
        links[event_url] = "View event"
    if len(links) > MAX_BUTTONS:
        tail = [event_url] if event_url in links else []
        keep = [u for u in links if u not in tail][: MAX_BUTTONS - len(tail)] + tail
        links = {url: links[url] for url in keep}
    view = discord.ui.View(timeout=None)
    for url, label in links.items():
        view.add_item(
            discord.ui.Button(
                style=discord.ButtonStyle.link,
                url=url,
                label=_clip(label, MAX_BUTTON_LABEL),
            )
        )
    return view
