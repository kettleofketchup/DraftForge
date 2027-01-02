"""Message text: admin text or the default sentence, then facts, then one link."""

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from django.conf import settings

from common.discord_format import discord_timestamp, plain_text
from seasons.models import Season, SeasonMatch
from seasons.models.choices import MatchStage, MatchStatus, SeasonFormat
from seasons.notices.config import PLACEHOLDER_RE
from seasons.notices.facts import Situation

CONTENT_MAX = 2000
REASON_MAX = 300
FIELD_MAX = 1024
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


def _result(match: SeasonMatch) -> str:
    """The outcome of a decided match."""
    if match.winner is None:
        if match.status == MatchStatus.FORFEIT:
            return "double forfeit"
        return f"{match.team_a_wins} – {match.team_b_wins} draw"
    if match.status == MatchStatus.FORFEIT:
        return f"{plain_text(match.winner.name)} win by forfeit"
    return _versus(match, f"{match.team_a_wins} – {match.team_b_wins}")


def _weeks(matches: tuple[SeasonMatch, ...]) -> str:
    first, last = matches[0].round, matches[-1].round
    return f"Week {first}" if first == last else f"Weeks {first} to {last}"


def _values(situation: Situation) -> dict[str, str]:
    values = {
        "season": plain_text(str(situation.season)),
        "league": plain_text(situation.season.league.name),
        "registration_closes": _time(situation.season.registration_closes_at),
    }
    if situation.team is not None:
        values["team"] = values["champion"] = plain_text(situation.team.name)
    if situation.matches:
        values["round"] = _weeks(situation.matches)
    match = situation.match
    if match is not None:
        values |= {
            "match": _versus(match),
            "match_time": _time(match.scheduled_at),
            "round": _round(situation, match),
            "result": _result(match),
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
    assert situation.team is not None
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
        assert situation.team is not None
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
    "season.registration_open": "Open season",
    "season.round_posted": "View schedule",
    "season.results_posted": "View match",
    "season.bracket_posted": "View playoffs",
    "season.champion_posted": "Open season",
}
# Where a message that is not about one match links to; else the teams tab.
_TABS: dict[str, str] = {
    "season.registration_open": "overview",
    "season.round_posted": "schedule",
    "season.bracket_posted": "playoffs",
    "season.champion_posted": "overview",
}


def _link(key: str, situation: Situation) -> list[dict[str, object]]:
    season = situation.season
    tab = _TABS.get(key, "teams")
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


def _post_sentence(key: str, situation: Situation, values: dict[str, str]) -> str:
    season = values["season"]
    if key == "season.match_reminder":
        return f"{values['match']} is coming up."
    if key == "season.registration_open":
        state = "open again" if situation.again else "open"
        return f"Registration is {state} for {season}!"
    if key == "season.round_posted":
        return f"New matches are up in {season}: {values['round']}."
    if key == "season.results_posted":
        if situation.again:
            return f"A result in {season} was corrected."
        return f"A new result is in for {season}."
    if key == "season.bracket_posted":
        return f"The playoffs of {season} are set."
    if key == "season.champion_posted":
        if situation.division is not None:
            season = f"{plain_text(situation.division.name)} of {season}"
        return f"{values['champion']} won {season}!"
    raise KeyError(key)


_POST_TITLES: dict[str, str] = {
    "season.match_reminder": "Match reminder",
    "season.registration_open": "Registration open",
    "season.round_posted": "New matches",
    "season.results_posted": "Result",
    "season.bracket_posted": "Playoffs",
    "season.champion_posted": "Champion",
}
_TITLES_AGAIN: dict[str, str] = {
    "season.registration_open": "Registration open again",
    "season.results_posted": "Result corrected",
}
_FORMATS: dict[str, str] = {
    SeasonFormat.SINGLE_ROUND_ROBIN: "Round robin",
    SeasonFormat.DOUBLE_ROUND_ROBIN: "Double round robin",
}


def _post_lines(key: str, situation: Situation, values: dict[str, str]) -> list[str]:
    match = situation.match
    if key == "season.match_reminder":
        return _facts(key, situation, values)
    if match is not None:
        scored = match.winner is not None and match.status != MatchStatus.FORFEIT
        teams = [] if scored else [values["match"]]
        return [f"{values['season']} · {values['round']}", *teams, values["result"]]
    lines = [f"{values['season']} · {values['league']}"]
    if key == "season.champion_posted":
        division = situation.division
        won = f" of {plain_text(division.name)}" if division is not None else ""
        lines.append(f"Champion{won}: {values['champion']}")
    return lines


def _format(season: Season) -> str:
    if season.format == SeasonFormat.SWISS:
        rounds = season.swiss_rounds
        name = f"Swiss, {rounds} round{'' if rounds == 1 else 's'}"
    else:
        name = _FORMATS[season.format]
    return f"{name}, Bo{season.match_best_of}"


def _roster_size(season: Season) -> str:
    low, high = season.roster_min, season.roster_max
    if low == high:
        return f"{low} player{'' if low == 1 else 's'}"
    return f"{low} to {high} players"


def _pairing(match: SeasonMatch) -> str:
    if match.team_b is None:
        assert match.team_a is not None
        return f"{plain_text(match.team_a.name)} has a bye"
    return _versus(match)


def _pairings(matches: list[SeasonMatch]) -> str:
    """One line each; those that do not fit are counted."""
    lines = [_pairing(match) for match in matches]
    shown = len(lines)
    while True:
        rest = len(lines) - shown
        text = "\n".join([*lines[:shown], *([f"and {rest} more"] if rest else [])])
        if len(text) <= FIELD_MAX:
            return text
        shown -= 1


def _post_fields(
    key: str, situation: Situation, values: dict[str, str]
) -> list[tuple[str, str]]:
    season = situation.season
    if key == "season.registration_open":
        closes = (
            [("Registration closes", values["registration_closes"])]
            if season.registration_closes_at is not None
            else []
        )
        return [*closes, ("Rosters", _roster_size(season)), ("Format", _format(season))]
    if not situation.matches:
        return []
    first = situation.matches[0]
    opening = [match for match in situation.matches if match.round == first.round]
    fields = [(_round(situation, first), _pairings(opening))]
    if first.default_slot_at is not None:
        fields.append(("Default match time", _time(first.default_slot_at)))
    return fields


def render_post(key: str, situation: Situation, custom_text: str) -> Post:
    """Text for a channel: team names only, never a player's."""
    values = _values(situation)
    opening = (
        _fill(custom_text, values)
        if custom_text
        else _post_sentence(key, situation, values)
    )
    title = _TITLES_AGAIN[key] if situation.again else _POST_TITLES[key]
    embed: dict[str, object] = {
        "title": title,
        "description": "\n".join(_post_lines(key, situation, values)),
        "color": POST_COLOR,
    }
    fields = _post_fields(key, situation, values)
    if fields:
        embed["fields"] = [
            {"name": name, "value": value, "inline": False} for name, value in fields
        ]
    return Post(
        title=title,
        content=clip(opening, CONTENT_MAX - MENTION_ROOM),
        embed=embed,
        components=_link(key, situation),
    )
