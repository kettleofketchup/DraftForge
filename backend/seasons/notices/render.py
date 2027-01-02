"""Message text: admin text or the default sentence, then facts, then one link."""

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from django.conf import settings

from common.discord_format import discord_timestamp, plain_text
from seasons.models import SeasonMatch
from seasons.models.choices import MatchStage
from seasons.notices.config import PLACEHOLDER_RE
from seasons.notices.facts import Situation

CONTENT_MAX = 2000
REASON_MAX = 300
# What a role mention in front of a post takes up.
MENTION_ROOM = 32
POST_COLOR = 0x5865F2
MUTE_FOOTER = "Mute these on the season page."
_ZWSP = "\u200b"
_PLAYOFF_ROUNDS: dict[int, str] = {0: "Final", 1: "Semifinals", 2: "Quarterfinals"}


@dataclass(frozen=True, slots=True)
class Rendered:
    content: str
    components: list[dict[str, object]]


@dataclass(frozen=True, slots=True)
class Post:
    title: str
    content: str
    embed: dict[str, object]
    components: list[dict[str, object]]


def clip(text: str, limit: int) -> str:
    """Shorten escaped text without leaving half an escape, timestamp or URL."""
    if len(text) <= limit:
        return text
    if limit < 1:
        return ""
    cut = text[: limit - 1]
    cut = re.sub(r"(?:<[^<>\s]*|\S*://\S*)$", "", cut)
    slashes = len(cut) - len(cut.rstrip("\\"))
    if slashes % 2:
        cut = cut[:-1]
    return f"{cut.rstrip()}…"


def _clip_raw(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[: limit - 1].rstrip()}…"


def _time(at: datetime | None) -> str:
    return "time not set" if at is None else discord_timestamp(at)


def _round(situation: Situation, match: SeasonMatch) -> str:
    if match.stage != MatchStage.PLAYOFF:
        return f"Week {match.round}"
    total = situation.season.playoff_size.bit_length() - 1
    return _PLAYOFF_ROUNDS.get(total - match.round, f"Playoff round {match.round}")


def _versus(match: SeasonMatch, middle: str = "vs") -> str:
    assert match.team_a is not None and match.team_b is not None
    return f"{plain_text(match.team_a.name)} {middle} {plain_text(match.team_b.name)}"


def _score(match: SeasonMatch) -> str:
    wins = Counter(game["winner_team_id"] for game in match.reported_games or [])
    return f"{wins[match.team_a_id]} – {wins[match.team_b_id]}"


def _values(situation: Situation) -> dict[str, str]:
    values = {
        "season": plain_text(str(situation.season)),
        "league": plain_text(situation.season.league.name),
        "team": plain_text(situation.team.name),
    }
    match = situation.match
    if match is not None:
        values |= {
            "match": _versus(match),
            "match_time": _time(match.scheduled_at),
            "round": _round(situation, match),
        }
    if match is not None and situation.proposal is not None:
        values |= {
            "old_time": _time(match.scheduled_at),
            "new_time": _time(situation.proposal.proposed_at),
        }
    elif match is not None and situation.old_time is not None:
        values |= {
            "old_time": _time(situation.old_time),
            "new_time": _time(match.scheduled_at),
        }
    return values


def _fill(text: str, values: dict[str, str]) -> str:
    """Escape what the admin typed and put the escaped values in, in one pass."""
    parts: list[str] = []
    for index, part in enumerate(PLACEHOLDER_RE.split(text)):
        if index % 2 and part in values:
            filled = values[part]
        else:
            typed = f"{{{part}}}" if index % 2 else part
            filled = plain_text(typed, keep_urls=True, single_line=False)
        # Two harmless halves must not join into a mention.
        if filled.endswith(("<", "@")):
            filled += _ZWSP
        parts.append(filled)
    return "".join(parts)


def _default_sentence(key: str, situation: Situation, values: dict[str, str]) -> str:
    match = situation.match
    team, season = values["team"], values["season"]
    if key == "season.team_approved":
        return f"Your team {team} was approved for {season}."
    if key == "season.team_rejected":
        return f"Your team {team} was not accepted into {season}."
    if key == "season.roster_added":
        return f"You were added to {team} for {season}."
    if key == "season.roster_removed":
        return f"You were removed from {team} in {season}."
    if key == "season.match_time_changed":
        return f"Your match {values['match']} moved to a new time."
    if key == "season.match_reminder":
        return f"Your match {values['match']} is coming up."
    assert match is not None and match.team_a is not None and match.team_b is not None
    other = match.team_b if match.team_a_id == situation.team.pk else match.team_a
    name = plain_text(other.name)
    if key == "season.result_review":
        return f"{name} reported a result for your match against them."
    if key == "season.reschedule_proposed":
        return f"{name} proposed a new time for your match against them."
    if key == "season.reschedule_declined":
        return f"{name} declined the new time for your match against them."
    raise KeyError(key)


_TEAM_OUTCOMES: dict[str, str] = {
    "season.team_approved": "approved",
    "season.team_rejected": "not accepted",
    "season.roster_added": "added to the roster",
    "season.roster_removed": "removed from the roster",
}


def _facts(key: str, situation: Situation, values: dict[str, str]) -> list[str]:
    match = situation.match
    if match is None:
        lines = [f"{values['season']} · {values['league']}"]
        lines.append(f"{values['team']}: {_TEAM_OUTCOMES[key]}")
        if key != "season.team_rejected":
            return lines
        reason = plain_text(_clip_raw(situation.team.status_reason.strip(), REASON_MAX))
        return [*lines, f"Reason: {reason}"] if reason else lines
    lines = [f"{values['season']} · {values['round']}"]
    if key == "season.result_review":
        return [
            *lines,
            _versus(match, _score(match)),
            "Agree with it or dispute it on the season page.",
        ]
    if key == "season.match_time_changed":
        decided = (
            "Staff set this time."
            if situation.by_staff
            else "The captains agreed on this time."
        )
        return [
            *lines,
            values["match"],
            f"Old time: {values['old_time']}",
            f"New time: {values['new_time']}",
            decided,
        ]
    if key == "season.match_reminder":
        return [*lines, values["match"], f"Match time: {values['match_time']}"]
    lines += [values["match"], f"Current time: {values['old_time']}"]
    if key == "season.reschedule_declined":
        return [*lines, f"Declined time: {values['new_time']}"]
    return [
        *lines,
        f"Proposed time: {values['new_time']}",
        "Accept or decline it on the season page.",
    ]


_BUTTONS: dict[str, str] = {
    "season.team_approved": "View team",
    "season.team_rejected": "View teams",
    "season.result_review": "Review result",
    "season.reschedule_proposed": "Review new time",
    "season.reschedule_declined": "View match",
    "season.match_time_changed": "View match",
    "season.roster_added": "View team",
    "season.roster_removed": "View teams",
    "season.match_reminder": "View match",
}


def _link(key: str, situation: Situation) -> list[dict[str, object]]:
    season = situation.season
    tab = "teams"
    if situation.match is not None:
        playoff = situation.match.stage == MatchStage.PLAYOFF
        tab = "playoffs" if playoff else "schedule"
    url = (
        f"{settings.SITE_URL.rstrip('/')}"
        f"/leagues/{season.league_id}/seasons/{season.pk}/{tab}"
    )
    button = {"type": 2, "style": 5, "label": _BUTTONS[key], "url": url}
    return [{"type": 1, "components": [button]}]


def render(
    key: str, situation: Situation, custom_text: str, *, mutable: bool
) -> Rendered:
    values = _values(situation)
    opening = (
        _fill(custom_text, values)
        if custom_text
        else _default_sentence(key, situation, values)
    )
    tail = "\n".join(_facts(key, situation, values))
    if mutable:
        tail += f"\n\n{MUTE_FOOTER}"
    opening = clip(opening, CONTENT_MAX - len(tail) - 2)
    return Rendered(f"{opening}\n\n{tail}".strip(), _link(key, situation))


def _post_sentence(key: str, values: dict[str, str]) -> str:
    if key == "season.match_reminder":
        return f"{values['match']} is coming up."
    raise KeyError(key)


_POST_TITLES: dict[str, str] = {"season.match_reminder": "Match reminder"}


def render_post(key: str, situation: Situation, custom_text: str) -> Post:
    """Text for a channel: team names only, never a player's."""
    values = _values(situation)
    opening = _fill(custom_text, values) if custom_text else _post_sentence(key, values)
    title = _POST_TITLES[key]
    return Post(
        title=title,
        content=clip(opening, CONTENT_MAX - MENTION_ROOM),
        embed={
            "title": title,
            "description": "\n".join(_facts(key, situation, values)),
            "color": POST_COLOR,
        },
        components=_link(key, situation),
    )
