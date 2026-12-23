import ast
import random
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from django.test import SimpleTestCase

from seasons.engine.standings import coin_flip_key, compute_standings
from seasons.engine.swiss import (
    C_MAX,
    MAX_EDGES,
    MAX_NODES,
    MAX_POINTS_DIFF,
    MAX_RANK_DISTANCE,
    W_BYE_RANK,
    W_RANK,
    W_REMATCH,
    W_SCORE,
    pair_next_round,
    pair_round_one,
    rematches,
    swiss_round_limit,
    tie_term,
)
from seasons.engine.types import MatchIn, Pair, Row, TeamIn

SEASON = 1
SWISS_TIEBREAKERS = ["buchholz_or_sb", "game_diff", "head_to_head"]

CostKey = tuple[int, int, int, int]
Outcome = Callable[[int, int, int], int]


def row(rank: int, team_id: int, points: int, *, withdrawn: bool = False) -> Row:
    return Row(rank, team_id, withdrawn, 0, 0, 0, 0, 0, 0, 0, points, 0)


def flat(rows_spec: list[tuple[int, int]]) -> list[Row]:
    return [row(i + 1, tid, pts) for i, (tid, pts) in enumerate(rows_spec)]


def as_tuples(pairs: list[Pair]) -> list[tuple[int, int | None]]:
    return [(p.a, p.b) for p in pairs]


def perfect_matchings(nodes: list[int]) -> Iterator[list[tuple[int, int]]]:
    if not nodes:
        yield []
        return
    first, rest = nodes[0], nodes[1:]
    for k, partner in enumerate(rest):
        for tail in perfect_matchings(rest[:k] + rest[k + 1 :]):
            yield [(first, partner), *tail]


def ordered_active(rows: list[Row]) -> list[Row]:
    return sorted(
        (r for r in rows if not r.withdrawn), key=lambda r: (r.rank, r.team_id)
    )


def lexicographic_cost(
    pairs: list[tuple[int, int]],
    bye: int | None,
    bottom: int | None,
    active: list[Row],
    played: set[frozenset[int]],
) -> CostKey:
    rem = sum(
        1
        for i, j in pairs
        if frozenset((active[i].team_id, active[j].team_id)) in played
    )
    score = sum(abs(active[i].points - active[j].points) for i, j in pairs)
    rank = sum(abs(i - j) for i, j in pairs)
    bye_dist = 0 if bye is None or bottom is None else bottom - bye
    return (rem, score, bye_dist, rank)


def oracle(
    rows: list[Row], played: set[frozenset[int]], byes: dict[int, int]
) -> tuple[CostKey, int]:
    active = ordered_active(rows)
    n = len(active)
    indices = list(range(n))
    if n % 2 == 0:
        options = [(None, None, indices)]
    else:
        fewest = min(byes.get(r.team_id, 0) for r in active)
        eligible = [i for i in indices if byes.get(active[i].team_id, 0) == fewest]
        bottom = eligible[-1]
        options = [(b, bottom, [i for i in indices if i != b]) for b in eligible]
    best: CostKey | None = None
    ties = 0
    for bye, bottom, nodes in options:
        for matching in perfect_matchings(nodes):
            key = lexicographic_cost(matching, bye, bottom, active, played)
            if best is None or key < best:
                best, ties = key, 1
            elif key == best:
                ties += 1
    assert best is not None
    return best, ties


def engine_cost(
    pairs: list[Pair],
    rows: list[Row],
    played: set[frozenset[int]],
    byes: dict[int, int],
) -> CostKey:
    active = ordered_active(rows)
    index = {r.team_id: i for i, r in enumerate(active)}
    matched = [(index[p.a], index[p.b]) for p in pairs if p.b is not None]
    bye = next((index[p.a] for p in pairs if p.b is None), None)
    bottom = None
    if bye is not None:
        fewest = min(byes.get(r.team_id, 0) for r in active)
        bottom = max(
            i for i, r in enumerate(active) if byes.get(r.team_id, 0) == fewest
        )
    return lexicographic_cost(matched, bye, bottom, active, played)


def assert_valid(case: SimpleTestCase, pairs: list[Pair], rows: list[Row]) -> None:
    active = {r.team_id for r in rows if not r.withdrawn}
    seen = [p.a for p in pairs] + [p.b for p in pairs if p.b is not None]
    case.assertEqual(sorted(seen), sorted(active))
    case.assertLessEqual(sum(1 for p in pairs if p.b is None), 1)


class SwissSimulation:
    def __init__(self, n: int, outcome: Outcome, *, season_pk: int = SEASON) -> None:
        self.teams = [TeamIn(i, False, None) for i in range(1, n + 1)]
        self.outcome = outcome
        self.season_pk = season_pk
        self.matches: list[MatchIn] = []
        self.played: set[frozenset[int]] = set()
        self.byes: dict[int, int] = {}
        self.rounds: list[list[Pair]] = []
        self.inputs: list[tuple[list[Row], set[frozenset[int]], dict[int, int]]] = []

    def rows(self) -> list[Row]:
        return compute_standings(
            self.teams,
            self.matches,
            points_model="game_points",
            tiebreakers=SWISS_TIEBREAKERS,
            format="swiss",
            current_round=len(self.rounds),
            season_pk=self.season_pk,
        )

    def play_round(self) -> tuple[list[Pair], float]:
        rnd = len(self.rounds) + 1
        started = time.perf_counter()
        if rnd == 1:
            pairs = pair_round_one([(t.id, None) for t in self.teams], self.season_pk)
        else:
            rows = self.rows()
            self.inputs.append((rows, set(self.played), dict(self.byes)))
            started = time.perf_counter()
            pairs = pair_next_round(rows, self.played, self.byes)
        elapsed = time.perf_counter() - started
        for p in pairs:
            if p.b is None:
                self.byes[p.a] = self.byes.get(p.a, 0) + 1
                self.matches.append(
                    MatchIn(
                        rnd,
                        "regular",
                        "completed",
                        p.a,
                        None,
                        0,
                        0,
                        p.a,
                        None,
                        False,
                        1,
                    )
                )
                continue
            winner = self.outcome(rnd, p.a, p.b)
            aw, bw = (1, 0) if winner == p.a else (0, 1)
            self.matches.append(
                MatchIn(
                    rnd,
                    "regular",
                    "completed",
                    p.a,
                    p.b,
                    aw,
                    bw,
                    winner,
                    None,
                    False,
                    1,
                )
            )
            self.played.add(frozenset((p.a, p.b)))
        self.rounds.append(pairs)
        return pairs, elapsed


def random_outcome(rng: random.Random) -> Outcome:
    return lambda rnd, a, b: a if rng.random() < 0.5 else b


class RoundOneTests(SimpleTestCase):
    def test_round_one_n6_golden(self) -> None:
        pairs = pair_round_one([(i, i) for i in range(1, 7)], SEASON)
        self.assertEqual(as_tuples(pairs), [(1, 4), (2, 5), (3, 6)])

    def test_round_one_n7_last_gets_bye(self) -> None:
        pairs = pair_round_one([(i, i) for i in range(1, 8)], SEASON)
        self.assertEqual(as_tuples(pairs), [(1, 4), (2, 5), (3, 6), (7, None)])

    def test_round_one_unseeded_follow_seeded_in_coin_flip_order(self) -> None:
        unseeded = [10, 11, 12, 13]
        flips = sorted(unseeded, key=lambda t: coin_flip_key(SEASON, t))
        pairs = pair_round_one(
            [(1, 1), (2, 2), (3, 3)] + [(t, None) for t in unseeded], SEASON
        )
        order = [1, 2, 3, *flips]
        self.assertEqual(
            as_tuples(pairs),
            [
                (order[0], order[3]),
                (order[1], order[4]),
                (order[2], order[5]),
                (order[6], None),
            ],
        )

    def test_round_one_order_independent_of_mmr(self) -> None:
        teams: list[tuple[int, int | None]] = [(t, None) for t in range(20, 29)]
        expected = pair_round_one(teams, SEASON)
        rng = random.Random(7)
        for _ in range(10):
            shuffled = teams[:]
            rng.shuffle(shuffled)
            self.assertEqual(pair_round_one(shuffled, SEASON), expected)

    def test_round_one_small_counts(self) -> None:
        self.assertEqual(pair_round_one([], SEASON), [])
        self.assertEqual(as_tuples(pair_round_one([(5, None)], SEASON)), [(5, None)])

    def test_swiss_round_limit(self) -> None:
        self.assertEqual(swiss_round_limit(0), 0)
        self.assertEqual(swiss_round_limit(1), 1)
        self.assertEqual(swiss_round_limit(6), 5)
        self.assertEqual(swiss_round_limit(7), 7)
        self.assertEqual(swiss_round_limit(32), 31)


class WeightTests(SimpleTestCase):
    def test_weights_are_lexicographic(self) -> None:
        max_tie = tie_term(MAX_NODES - 1, MAX_NODES - 1)
        self.assertLess(max_tie, 2**11)
        self.assertLess(MAX_EDGES * max_tie, 2**16)
        self.assertEqual(W_RANK, 2**16)
        rank_and_ties = MAX_EDGES * MAX_RANK_DISTANCE * W_RANK + MAX_EDGES * max_tie
        self.assertGreater(W_BYE_RANK, rank_and_ties)
        self.assertGreater(W_SCORE, MAX_RANK_DISTANCE * W_BYE_RANK + rank_and_ties)
        below_rematch = (
            MAX_EDGES * MAX_POINTS_DIFF * W_SCORE
            + MAX_RANK_DISTANCE * W_BYE_RANK
            + rank_and_ties
        )
        self.assertGreater(W_REMATCH, below_rematch)
        max_edge = (
            W_REMATCH + MAX_POINTS_DIFF * W_SCORE + MAX_RANK_DISTANCE * W_RANK + max_tie
        )
        self.assertGreater(C_MAX, max_edge)
        self.assertGreater(C_MAX, MAX_RANK_DISTANCE * W_BYE_RANK + max_tie)

    def test_networkx_imported_only_by_swiss(self) -> None:
        backend = Path(__file__).resolve().parents[2]
        importers = []
        for path in backend.rglob("*.py"):
            if ".venv" in path.parts or "node_modules" in path.parts:
                continue
            try:
                tree = ast.parse(path.read_text())
            except (SyntaxError, UnicodeDecodeError):
                continue
            for node in ast.walk(tree):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                if any(n.split(".")[0] == "networkx" for n in names):
                    importers.append(path.relative_to(backend).as_posix())
        self.assertEqual(sorted(set(importers)), ["seasons/engine/swiss.py"])


class PairNextRoundTests(SimpleTestCase):
    def test_empty_and_single(self) -> None:
        self.assertEqual(pair_next_round([], set(), {}), [])
        self.assertEqual(
            as_tuples(pair_next_round(flat([(4, 3)]), set(), {4: 2})), [(4, None)]
        )

    def test_score_groups_and_adjacent_rank(self) -> None:
        rows = flat([(1, 2), (2, 2), (3, 1), (4, 1), (5, 0), (6, 0)])
        self.assertEqual(
            as_tuples(pair_next_round(rows, set(), {})), [(1, 2), (3, 4), (5, 6)]
        )

    def test_bottom_eligible_team_gets_bye_over_rank_savings(self) -> None:
        rows = flat([(10, 1), (11, 1), (12, 1), (13, 1), (14, 1)])
        played = {frozenset((11, 12)), frozenset((12, 13))}
        pairs = pair_next_round(rows, played, {})
        self.assertEqual(as_tuples(pairs), [(10, 12), (11, 13), (14, None)])
        self.assertEqual(rematches(pairs, played), 0)
        cost_bottom = engine_cost(pairs, rows, played, {})
        self.assertEqual(cost_bottom[3], 4)
        alternative = [Pair(10, 11), Pair(12, 14), Pair(13, None)]
        self.assertEqual(rematches(alternative, played), 0)
        self.assertEqual(engine_cost(alternative, rows, played, {})[3], 3)

    def test_five_team_lowest_not_bye_to_avoid_rematch(self) -> None:
        rows = flat([(10, 1), (11, 1), (12, 1), (13, 1), (14, 1)])
        played = {frozenset((10, 11)), frozenset((10, 12)), frozenset((10, 13))}
        pairs = pair_next_round(rows, played, {})
        self.assertEqual(as_tuples(pairs), [(10, 14), (11, 12), (13, None)])
        self.assertEqual(rematches(pairs, played), 0)

    def test_bye_node_only_to_fewest_byes(self) -> None:
        rows = flat([(10, 3), (11, 2), (12, 2), (13, 1), (14, 1)])
        played = {
            frozenset(p)
            for p in [(11, 12), (13, 14), (11, 13), (12, 14), (11, 14), (12, 13)]
        }
        byes = {11: 1, 12: 1, 13: 1, 14: 1}
        pairs = pair_next_round(rows, played, byes)
        self.assertEqual([p.a for p in pairs if p.b is None], [10])
        self.assertEqual(rematches(pairs, played), 2)

        level = flat([(10, 2), (11, 2), (12, 2), (13, 2), (14, 2)])
        everyone = {10: 1, 11: 1, 12: 1, 13: 1, 14: 1}
        pairs = pair_next_round(level, set(), everyone)
        self.assertEqual([p.a for p in pairs if p.b is None], [14])

        mixed = {10: 2, 11: 1, 12: 1, 13: 2, 14: 2}
        pairs = pair_next_round(level, set(), mixed)
        self.assertEqual([p.a for p in pairs if p.b is None], [12])

    def test_withdrawn_never_paired(self) -> None:
        rows = [
            row(1, 1, 3),
            row(2, 2, 2),
            row(3, 3, 2),
            row(4, 4, 1),
            row(5, 5, 4, withdrawn=True),
            row(6, 6, 0, withdrawn=True),
        ]
        pairs = pair_next_round(rows, set(), {})
        teams = {p.a for p in pairs} | {p.b for p in pairs}
        self.assertNotIn(5, teams)
        self.assertNotIn(6, teams)
        assert_valid(self, pairs, rows)

        rows[3] = row(4, 4, 1, withdrawn=True)
        pairs = pair_next_round(rows, set(), {})
        assert_valid(self, pairs, rows)
        self.assertEqual(sum(1 for p in pairs if p.b is None), 1)

    def test_single_active_team_gets_bye(self) -> None:
        rows = [row(1, 1, 3), row(2, 2, 2, withdrawn=True)]
        self.assertEqual(as_tuples(pair_next_round(rows, set(), {1: 1})), [(1, None)])

    def test_deterministic(self) -> None:
        rng = random.Random(11)
        sim = SwissSimulation(13, random_outcome(rng))
        for _ in range(4):
            sim.play_round()
        rows, played, byes = sim.inputs[-1]
        expected = pair_next_round(rows, played, byes)
        for _ in range(5):
            shuffled = rows[:]
            rng.shuffle(shuffled)
            self.assertEqual(
                pair_next_round(shuffled, set(played), dict(byes)), expected
            )

    def test_cost_exact_vs_brute_force_n_le_10(self) -> None:
        rng = random.Random(2026)
        checked = 0
        for n in range(2, 11):
            for _ in range(12):
                sim = SwissSimulation(
                    n, random_outcome(rng), season_pk=rng.randint(1, 10**6)
                )
                for _ in range(rng.randint(1, max(1, swiss_round_limit(n) - 1))):
                    sim.play_round()
                rows = sim.rows()
                if rng.random() < 0.3 and n > 3:
                    victim = rng.choice(rows)
                    rows = [
                        r
                        if r is not victim
                        else row(r.rank, r.team_id, r.points, withdrawn=True)
                        for r in rows
                    ]
                pairs = pair_next_round(rows, sim.played, sim.byes)
                assert_valid(self, pairs, rows)
                best, _ = oracle(rows, sim.played, sim.byes)
                self.assertEqual(engine_cost(pairs, rows, sim.played, sim.byes), best)
                checked += 1
        self.assertGreater(checked, 100)

    def test_no_rematch_property_n4_to_32(self) -> None:
        rng = random.Random(4)
        for n in range(4, 33):
            sim = SwissSimulation(n, random_outcome(rng), season_pk=n)
            for _ in range(n // 2 - 1):
                pairs, _ = sim.play_round()
                self.assertEqual(
                    rematches(pairs, sim.played - self._this_round(pairs)), 0, n
                )
            seen: set[frozenset[int]] = set()
            for pairs in sim.rounds:
                for p in pairs:
                    if p.b is None:
                        continue
                    key = frozenset((p.a, p.b))
                    self.assertNotIn(key, seen, (n, p))
                    seen.add(key)

    @staticmethod
    def _this_round(pairs: list[Pair]) -> set[frozenset[int]]:
        return {frozenset((p.a, p.b)) for p in pairs if p.b is not None}

    def test_at_most_one_bye_per_team(self) -> None:
        rng = random.Random(9)
        for n in (5, 7, 9, 11, 15):
            sim = SwissSimulation(n, random_outcome(rng), season_pk=n)
            for _ in range(swiss_round_limit(n)):
                sim.play_round()
            self.assertTrue(all(v == 1 for v in sim.byes.values()), (n, sim.byes))
            self.assertEqual(len(sim.byes), n)

    def test_golden_multi_round_swiss(self) -> None:
        sim = SwissSimulation(8, random_outcome(random.Random(7)))
        for _ in range(4):
            sim.play_round()
        self.assertEqual(
            [as_tuples(r) for r in sim.rounds],
            GOLDEN_8_TEAMS_4_ROUNDS,
        )
        alternatives = 0
        for rows, played, byes in sim.inputs:
            _, ties = oracle(rows, played, byes)
            alternatives = max(alternatives, ties)
        self.assertGreater(alternatives, 1)

    def test_timing_n31_n32_full_rounds_under_1s(self) -> None:
        for n in (31, 32):
            sim = SwissSimulation(n, random_outcome(random.Random(n)), season_pk=n)
            for _ in range(swiss_round_limit(n)):
                pairs, elapsed = sim.play_round()
                self.assertLess(elapsed, 1.0, (n, len(sim.rounds)))
                self.assertEqual(len(pairs), (n + 1) // 2)


GOLDEN_8_TEAMS_4_ROUNDS: list[list[tuple[int, int | None]]] = [
    [(7, 5), (4, 2), (8, 3), (6, 1)],
    [(7, 4), (6, 3), (8, 5), (2, 1)],
    [(6, 4), (3, 7), (1, 8), (2, 5)],
    [(6, 5), (4, 3), (1, 7), (8, 2)],
]
