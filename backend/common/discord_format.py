import re
from datetime import datetime
from typing import Literal

from discord.utils import escape_markdown, escape_mentions
from django.utils import timezone

DiscordTimestampStyle = Literal["t", "T", "d", "D", "f", "F", "R"]

_CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\x7f]")
# Stops at brackets and backslashes so a URL cannot hide part of a masked link.
_URL = re.compile(r"(?:https?|steam)://[^\s<>\[\]()\\]+", re.IGNORECASE)
_INVITE = re.compile(r"(discord\.gg|discord(?:app)?\.com/invite)/", re.IGNORECASE)
_ZWSP = "\u200b"
# Stand-ins that escape_markdown ignores; _CONTROL removes them from the input.
_URL_MARK, _OPEN, _CLOSE = "\x00", "\x01", "\x02"


def discord_timestamp(dt: datetime, style: DiscordTimestampStyle = "F") -> str:
    if timezone.is_naive(dt):
        raise ValueError("discord_timestamp needs an aware datetime")
    return f"<t:{int(dt.timestamp())}:{style}>"


def plain_text(value: str, *, keep_urls: bool = False, single_line: bool = True) -> str:
    """Escape user text so Discord shows it literally: no markup, mentions or
    masked links. URLs are broken too unless ``keep_urls``."""
    if single_line:
        value = " ".join(value.split())
    text = _CONTROL.sub("", value)
    urls: list[str] = _URL.findall(text) if keep_urls else []
    if keep_urls:
        text = _URL.sub(_URL_MARK, text)
    text = text.replace("[", _OPEN).replace("]", _CLOSE)
    text = escape_markdown(text, ignore_links=False)
    text = text.replace(_OPEN, r"\[").replace(_CLOSE, r"\]")
    # Mentions, emoji, timestamps and navigation all open with "<"; so does
    # <url>, which only hides the preview of a kept URL.
    text = re.sub(rf"<(?!{_URL_MARK})", f"<{_ZWSP}", text)
    if keep_urls:
        kept = iter(urls)
        text = re.sub(_URL_MARK, lambda _: next(kept), text)
    else:
        text = text.replace("://", f":{_ZWSP}//")
        text = _INVITE.sub(rf"\1{_ZWSP}/", text)
    return escape_mentions(text)
