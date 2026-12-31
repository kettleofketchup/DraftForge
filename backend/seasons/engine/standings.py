import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field

from seasons.engine.types import MatchIn, Row, TeamIn

COIN_FLIP = "coin_flip_seed"
HEAD_TO_HEAD = "head_to_head"
GAME_DIFF = "game_diff"
GAME_WINS = "game_wins"
BUCHHOLZ_OR_SB = "buchholz_or_sb"
THREE_ONE_ZERO = "three_one_zero"
SWISS = "swiss"


def coin_flip_key(season_pk: int, team_pk: int) -> str:
    return hashlib.sha256(f"{season_pk}:{team_pk}".encode()).hexdigest()


def sweep_wins(best_of: int) -> int:
    return (best_of + 2) // 2


@dataclass(frozen=True)
class _Result:
    team: int
    opponent: int | None
    game_wins: int
    game_losses: int
    outcome: str


@dataclass
class _Tally:
    played: int = 0
    wins: int = 0
    draws: int = 0
    losses: int = 0
    game_wins: int = 0
    game_losses: int = 0
    byes: int = 0
    results: list[_Result] = field(default_factory=list)


def _counts(match: MatchIn, current_round: int) -> bool:
    if match.stage != "regular":
        return False
    if match.status == "forfeit":
        return match.round <= current_round
    if match.status != "completed":
        return False
    if match.team_b is None:
        return match.round <= current_round
    return True


def _results(match: MatchIn) -> list[_Result]:
    a, b = match.team_a, match.team_b
    sweep = sweep_wins(match.best_of)
    if b is None:
        return [_Result(a, None, sweep, 0, "win")]
    if match.status == "forfeit":
        if match.double_forfeit:
            return [_Result(a, b, 0, 0, "loss"), _Result(b, a, 0, 0, "loss")]
        loser = match.forfeit_by
        if loser == a:
            return [_Result(a, b, 0, sweep, "loss"), _Result(b, a, sweep, 0, "win")]
        return [_Result(a, b, sweep, 0, "win"), _Result(b, a, 0, sweep, "loss")]
    aw, bw = match.a_wins, match.b_wins
    if match.winner == a:
        oa, ob = "win", "loss"
    elif match.winner == b:
        oa, ob = "loss", "win"
    else:
        oa = ob = "draw"
    return [_Result(a, b, aw, bw, oa), _Result(b, a, bw, aw, ob)]


def _points(results: list[_Result], points_model: str) -> int:
    if points_model == THREE_ONE_ZERO:
        return sum(
            3 if r.outcome == "win" else 1 if r.outcome == "draw" else 0
            for r in results
        )
    return sum(r.game_wins for r in results)


def compute_standings(
    teams: list[TeamIn],
    matches: list[MatchIn],
    *,
    points_model: str,
    tiebreakers: list[str],
    format: str,
    current_round: int,
    season_pk: int,
) -> list[Row]:
    tallies: dict[int, _Tally] = {t.id: _Tally() for t in teams}
    for match in matches:
        if not _counts(match, current_round):
            continue
        for result in _results(match):
            tally = tallies.get(result.team)
            if tally is None:
                continue
            tally.played += 1
            tally.game_wins += result.game_wins
            tally.game_losses += result.game_losses
            if result.outcome == "win":
                tally.wins += 1
            elif result.outcome == "draw":
                tally.draws += 1
            else:
                tally.losses += 1
            if result.opponent is None:
                tally.byes += 1
            tally.results.append(result)

    points = {tid: _points(t.results, points_model) for tid, t in tallies.items()}
    buchholz_or_sb = {
        tid: _buchholz(t, points[tid], points)
        if format == SWISS
        else _sonneborn_berger(t, points)
        for tid, t in tallies.items()
    }
    h2h_values: dict[int, float] = {}

    def head_to_head(group: list[int]) -> dict[int, float] | None:
        members = set(group)
        meetings: dict[int, list[_Result]] = {tid: [] for tid in group}
        met: set[frozenset[int]] = set()
        for tid in group:
            for result in tallies[tid].results:
                if result.opponent in members:
                    meetings[tid].append(result)
                    met.add(frozenset((tid, result.opponent)))
        needed = len(group) * (len(group) - 1) // 2
        if len(met) < needed:
            return None
        values = {tid: float(_points(meetings[tid], points_model)) for tid in group}
        h2h_values.update(values)
        return values

    def static(values: dict[int, float]) -> Callable[[list[int]], dict[int, float]]:
        return lambda group: {tid: values[tid] for tid in group}

    keys: dict[str, Callable[[list[int]], dict[int, float] | None]] = {
        HEAD_TO_HEAD: head_to_head,
        GAME_DIFF: static(
            {tid: float(t.game_wins - t.game_losses) for tid, t in tallies.items()}
        ),
        GAME_WINS: static({tid: float(t.game_wins) for tid, t in tallies.items()}),
        BUCHHOLZ_OR_SB: static(buchholz_or_sb),
    }
    order = [tb for tb in tiebreakers if tb != COIN_FLIP]
    coin = {tid: coin_flip_key(season_pk, tid) for tid in tallies}

    def break_ties(group: list[int]) -> list[int]:
        if len(group) <= 1:
            return group
        for tb in order:
            key = keys.get(tb)
            if key is None:
                continue
            values = key(group)
            if values is None:
                continue
            distinct = sorted({values[tid] for tid in group}, reverse=True)
            if len(distinct) == 1:
                continue
            ranked: list[int] = []
            for value in distinct:
                ranked += break_ties([tid for tid in group if values[tid] == value])
            return ranked
        return sorted(group, key=lambda tid: (coin[tid], tid))

    def rank(ids: list[int]) -> list[int]:
        ranked: list[int] = []
        for value in sorted({points[tid] for tid in ids}, reverse=True):
            ranked += break_ties(sorted(tid for tid in ids if points[tid] == value))
        return ranked

    withdrawn = {t.id for t in teams if t.withdrawn}
    active_ids = [tid for tid in tallies if tid not in withdrawn]
    final = rank(active_ids) + rank([tid for tid in tallies if tid in withdrawn])

    shown = [tb for tb in dict.fromkeys(tiebreakers) if tb != COIN_FLIP and tb in keys]
    rows: list[Row] = []
    for position, tid in enumerate(final, start=1):
        tally = tallies[tid]
        tiebreak: dict[str, float] = {}
        for tb in shown:
            if tb == HEAD_TO_HEAD:
                tiebreak[tb] = h2h_values.get(tid, 0.0)
            else:
                values = keys[tb]([tid])
                assert values is not None
                tiebreak[tb] = values[tid]
        rows.append(
            Row(
                rank=position,
                team_id=tid,
                withdrawn=tid in withdrawn,
                played=tally.played,
                wins=tally.wins,
                draws=tally.draws,
                losses=tally.losses,
                game_wins=tally.game_wins,
                game_losses=tally.game_losses,
                game_diff=tally.game_wins - tally.game_losses,
                points=points[tid],
                byes=tally.byes,
                tiebreak=tiebreak,
            )
        )
    return rows


def _buchholz(tally: _Tally, own: int, points: dict[int, int]) -> float:
    total = 0
    for result in tally.results:
        if result.opponent is None:
            total += own
        else:
            total += points.get(result.opponent, 0)
    return float(total)


def _sonneborn_berger(tally: _Tally, points: dict[int, int]) -> float:
    total = 0.0
    for result in tally.results:
        if result.opponent is None:
            continue
        if result.outcome == "win":
            total += points.get(result.opponent, 0)
        elif result.outcome == "draw":
            total += points.get(result.opponent, 0) / 2
    return total
