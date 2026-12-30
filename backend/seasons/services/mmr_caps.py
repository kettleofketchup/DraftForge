from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from seasons.models import Division, Season, SeasonTeam
from seasons.models.choices import MemberRole

CapKind = Literal["team_total", "player_max"]
ChangeKind = Literal["add", "role"]


@dataclass(frozen=True)
class EffectiveCaps:
    team_total: int | None
    player_max: int | None


@dataclass(frozen=True)
class RosterEntry:
    user_id: int
    role: str


@dataclass(frozen=True)
class CapViolation:
    kind: CapKind
    limit: int
    actual: int
    member_user_id: int | None
    input_user_ids: frozenset[int]


@dataclass(frozen=True)
class RosterChange:
    before: tuple[RosterEntry, ...]
    changed_user_id: int
    kind: ChangeKind


class MmrCapRefused(Exception):
    def __init__(
        self, violations: list[CapViolation], league_member_ids: frozenset[int]
    ) -> None:
        super().__init__(violations[0].kind)
        self.violations = violations
        self.league_member_ids = league_member_ids


@dataclass(frozen=True)
class RosterMmr:
    total: int
    average: int | None
    max_member_mmr: int | None
    max_member_user_id: int | None
    unknown_user_ids: frozenset[int]
    player_ids: frozenset[int]


def _resolve(season: Season, division: Division | None) -> EffectiveCaps:
    def pick(field: str) -> int | None:
        value = getattr(division, field) if division is not None else None
        return value if value is not None else getattr(season, field)

    return EffectiveCaps(
        team_total=pick("team_mmr_total_cap"), player_max=pick("player_mmr_cap")
    )


def effective_caps(team: SeasonTeam, division: Division | None = None) -> EffectiveCaps:
    division = division or team.division
    if division is None:
        division = team.season.divisions.filter(is_default=True).first()
    return _resolve(team.season, division)


def division_caps(
    season: Season, divisions: Iterable[Division]
) -> dict[int, EffectiveCaps]:
    return {d.pk: _resolve(season, d) for d in divisions}


def season_default_caps(season: Season, divisions: Iterable[Division]) -> EffectiveCaps:
    default = next((d for d in divisions if d.is_default), None)
    return _resolve(season, default)


def _mmr(mmrs: Mapping[int, int], user_id: int) -> int:
    return mmrs.get(user_id) or 0


def roster_mmr(entries: Sequence[RosterEntry], mmrs: Mapping[int, int]) -> RosterMmr:
    player_ids = frozenset(e.user_id for e in entries if e.role == MemberRole.PLAYER)
    known_players = [_mmr(mmrs, uid) for uid in player_ids if _mmr(mmrs, uid) > 0]
    known = [
        (e.user_id, _mmr(mmrs, e.user_id)) for e in entries if _mmr(mmrs, e.user_id) > 0
    ]
    top = min(known, key=lambda pair: (-pair[1], pair[0])) if known else None
    return RosterMmr(
        total=sum(_mmr(mmrs, uid) for uid in player_ids),
        average=round(sum(known_players) / len(known_players))
        if known_players
        else None,
        max_member_mmr=top[1] if top else None,
        max_member_user_id=top[0] if top else None,
        unknown_user_ids=frozenset(
            e.user_id for e in entries if _mmr(mmrs, e.user_id) <= 0
        ),
        player_ids=player_ids,
    )


def _player_max(
    limit: int, user_id: int, mmrs: Mapping[int, int]
) -> CapViolation | None:
    mmr = _mmr(mmrs, user_id)
    if mmr <= limit:
        return None
    return CapViolation(
        kind="player_max",
        limit=limit,
        actual=mmr,
        member_user_id=user_id,
        input_user_ids=frozenset({user_id}),
    )


def _team_total(limit: int, summary: RosterMmr) -> CapViolation:
    return CapViolation(
        kind="team_total",
        limit=limit,
        actual=summary.total,
        member_user_id=None,
        input_user_ids=summary.player_ids,
    )


def find_violations(
    caps: EffectiveCaps, entries: Sequence[RosterEntry], mmrs: Mapping[int, int]
) -> list[CapViolation]:
    violations: list[CapViolation] = []
    if caps.player_max is not None:
        over = [
            v
            for e in entries
            if (v := _player_max(caps.player_max, e.user_id, mmrs)) is not None
        ]
        over.sort(key=lambda v: (-v.actual, v.member_user_id or 0))
        violations.extend(over)
    if caps.team_total is not None:
        summary = roster_mmr(entries, mmrs)
        if summary.total > caps.team_total:
            violations.append(_team_total(caps.team_total, summary))
    return violations


def change_violations(
    caps: EffectiveCaps,
    before: Sequence[RosterEntry],
    after: Sequence[RosterEntry],
    changed_user_id: int,
    kind: ChangeKind,
    mmrs: Mapping[int, int],
) -> list[CapViolation]:
    violations: list[CapViolation] = []
    if kind == "add" and caps.player_max is not None:
        added = _player_max(caps.player_max, changed_user_id, mmrs)
        if added is not None:
            violations.append(added)
    if caps.team_total is not None:
        post = roster_mmr(after, mmrs)
        if post.total > caps.team_total and post.total > roster_mmr(before, mmrs).total:
            violations.append(_team_total(caps.team_total, post))
    return violations
