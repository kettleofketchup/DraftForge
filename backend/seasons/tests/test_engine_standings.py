import ast
import hashlib
import random
from collections.abc import Callable, Iterable
from itertools import count
from pathlib import Path

from django.test import SimpleTestCase

from seasons.engine.round_robin import round_robin
from seasons.engine.standings import coin_flip_key, compute_standings
from seasons.engine.types import MatchIn, Row, TeamIn

SEASON = 1
RR = "single_round_robin"
DRR = "double_round_robin"
SWISS = "swiss"


def played(rnd: int, a: int, b: int, aw: int, bw: int, bo: int = 3) -> MatchIn:
    winner = a if aw > bw else b if bw > aw else None
    return MatchIn(rnd, "regular", "completed", a, b, aw, bw, winner, None, False, bo)


def bye(rnd: int, a: int, bo: int = 3) -> MatchIn:
    return MatchIn(rnd, "regular", "completed", a, None, 0, 0, a, None, False, bo)


def forfeit(rnd: int, a: int, b: int, by: int, bo: int = 3) -> MatchIn:
    winner = b if by == a else a
    return MatchIn(rnd, "regular", "forfeit", a, b, 0, 0, winner, by, False, bo)


def double_forfeit(rnd: int, a: int, b: int, bo: int = 3) -> MatchIn:
    return MatchIn(rnd, "regular", "forfeit", a, b, 0, 0, None, None, True, bo)


def scheduled(rnd: int, a: int, b: int, bo: int = 3) -> MatchIn:
    return MatchIn(rnd, "regular", "scheduled", a, b, 0, 0, None, None, False, bo)


def standings(
    team_ids: Iterable[int],
    matches: list[MatchIn],
    *,
    points_model: str = "game_points",
    tiebreakers: list[str] | None = None,
    format: str = RR,
    current_round: int = 99,
    withdrawn: Iterable[int] = (),
    season_pk: int = SEASON,
) -> list[Row]:
    gone = set(withdrawn)
    teams = [TeamIn(t, t in gone, None) for t in team_ids]
    return compute_standings(
        teams,
        matches,
        points_model=points_model,
        tiebreakers=tiebreakers if tiebreakers is not None else [],
        format=format,
        current_round=current_round,
        season_pk=season_pk,
    )


def by_team(rows: list[Row]) -> dict[int, Row]:
    return {r.team_id: r for r in rows}


def order(rows: list[Row]) -> list[int]:
    return [r.team_id for r in rows]


def coin_rank(ids: Iterable[int]) -> list[int]:
    return sorted(ids, key=lambda t: coin_flip_key(SEASON, t))


def ids_where(n: int, predicate: Callable[..., bool]) -> tuple[int, ...]:
    pool = count(100)
    while True:
        candidate = tuple(next(pool) for _ in range(n))
        if predicate(*candidate):
            return candidate


class EngineIsolationTest(SimpleTestCase):
    def test_engine_modules_import_no_django(self) -> None:
        engine = Path(__file__).resolve().parent.parent / "engine"
        modules = sorted(engine.glob("*.py"))
        self.assertTrue(modules)
        for module in modules:
            tree = ast.parse(module.read_text())
            names: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names.add(node.module)
            for name in names:
                self.assertNotIn("django", name, module.name)
                self.assertNotIn("rest_framework", name, module.name)
                self.assertFalse(name.startswith("seasons.models"), module.name)


class CoinFlipTest(SimpleTestCase):
    def test_coin_flip_key_is_sha256_hex(self) -> None:
        key = coin_flip_key(7, 42)
        self.assertEqual(len(key), 64)
        self.assertEqual(key, coin_flip_key(7, 42))
        self.assertEqual(key, hashlib.sha256(b"7:42").hexdigest())
        self.assertNotEqual(key, coin_flip_key(42, 7))

    def test_coin_flip_final_and_deterministic(self) -> None:
        teams = [11, 12, 13, 14, 15, 16]
        rows = standings(teams, [], tiebreakers=["game_diff"])
        self.assertEqual(order(rows), coin_rank(teams))
        self.assertEqual([r.rank for r in rows], [1, 2, 3, 4, 5, 6])
        shuffled = list(reversed(teams))
        self.assertEqual(rows, standings(shuffled, [], tiebreakers=["game_diff"]))
        explicit = standings(teams, [], tiebreakers=["coin_flip_seed", "game_diff"])
        self.assertEqual(order(explicit), coin_rank(teams))


class PointsTest(SimpleTestCase):
    def test_game_points_and_three_one_zero(self) -> None:
        a, b, c = 1, 2, 3
        matches = [played(1, a, b, 2, 1), played(2, c, a, 2, 0), played(3, b, c, 2, 0)]
        gp = by_team(standings([a, b, c], matches))
        self.assertEqual((gp[a].points, gp[b].points, gp[c].points), (2, 3, 2))
        self.assertEqual((gp[a].wins, gp[a].losses, gp[a].draws), (1, 1, 0))
        self.assertEqual(
            (gp[a].game_wins, gp[a].game_losses, gp[a].game_diff), (2, 3, -1)
        )
        self.assertEqual(gp[b].game_diff, 1)
        tz = by_team(standings([a, b, c], matches, points_model="three_one_zero"))
        self.assertEqual({t: r.points for t, r in tz.items()}, {a: 3, b: 3, c: 3})
        self.assertEqual(order(standings([a, b, c], matches))[0], b)

    def test_bo2_draws(self) -> None:
        a, b, c = 1, 2, 3
        matches = [
            played(1, a, b, 1, 1, bo=2),
            played(2, a, c, 2, 0, bo=2),
            played(3, c, b, 2, 0, bo=2),
        ]
        tz = by_team(standings([a, b, c], matches, points_model="three_one_zero"))
        self.assertEqual({t: r.points for t, r in tz.items()}, {a: 4, b: 1, c: 3})
        self.assertEqual({t: r.draws for t, r in tz.items()}, {a: 1, b: 1, c: 0})
        self.assertEqual(tz[a].played, 2)
        gp = by_team(standings([a, b, c], matches))
        self.assertEqual({t: r.points for t, r in gp.items()}, {a: 3, b: 1, c: 2})

    def test_bye_sweep_credit_only_when_round_open(self) -> None:
        a, b = 1, 2
        matches = [played(1, a, b, 2, 0), bye(3, a)]
        before = by_team(standings([a, b], matches, current_round=2))
        self.assertEqual(
            (before[a].played, before[a].wins, before[a].byes, before[a].game_wins),
            (1, 1, 0, 2),
        )
        after = by_team(standings([a, b], matches, current_round=3))
        self.assertEqual(
            (after[a].played, after[a].wins, after[a].byes, after[a].game_wins),
            (2, 2, 1, 4),
        )
        self.assertEqual((after[a].game_losses, after[a].points), (0, 4))
        for row in after.values():
            self.assertEqual(row.played, row.wins + row.draws + row.losses)
        for bo, sweep in ((1, 1), (2, 2), (3, 2), (5, 3)):
            row = by_team(standings([a], [bye(1, a, bo=bo)], current_round=1))[a]
            self.assertEqual((row.game_wins, row.points), (sweep, sweep), bo)
            row = by_team(
                standings([a], [bye(1, a, bo=bo)], points_model="three_one_zero")
            )[a]
            self.assertEqual(row.points, 3)

    def test_future_forfeit_counts_only_when_open(self) -> None:
        a, b = 1, 2
        matches = [forfeit(4, a, b, by=b)]
        early = by_team(standings([a, b], matches, current_round=3, withdrawn=[b]))
        self.assertEqual((early[a].played, early[b].played, early[a].points), (0, 0, 0))
        open_ = by_team(standings([a, b], matches, current_round=4, withdrawn=[b]))
        self.assertEqual(
            (open_[a].played, open_[a].wins, open_[a].game_wins, open_[a].points),
            (1, 1, 2, 2),
        )
        self.assertEqual(
            (open_[b].played, open_[b].losses, open_[b].game_losses, open_[b].points),
            (1, 1, 2, 0),
        )
        self.assertEqual(open_[a].byes, 0)

    def test_completed_match_played_early_always_counts(self) -> None:
        a, b = 1, 2
        rows = by_team(standings([a, b], [played(5, a, b, 2, 0)], current_round=1))
        self.assertEqual(rows[a].wins, 1)

    def test_double_forfeit_loss_zero_points(self) -> None:
        a, b = 1, 2
        matches = [double_forfeit(1, a, b)]
        for model in ("game_points", "three_one_zero"):
            rows = by_team(
                standings([a, b], matches, points_model=model, current_round=1)
            )
            for team in (a, b):
                self.assertEqual(
                    (
                        rows[team].played,
                        rows[team].losses,
                        rows[team].wins,
                        rows[team].points,
                        rows[team].game_wins,
                        rows[team].game_losses,
                    ),
                    (1, 1, 0, 0, 0, 0),
                )
        future = by_team(standings([a, b], [double_forfeit(2, a, b)], current_round=1))
        self.assertEqual(future[a].played, 0)

    def test_cancelled_ignored(self) -> None:
        a, b = 1, 2
        ignored = [
            MatchIn(1, "regular", "cancelled", a, b, 2, 0, a, None, False, 3),
            MatchIn(1, "regular", "cancelled", a, None, 0, 0, a, None, False, 3),
            MatchIn(1, "regular", "reported", a, b, 0, 0, None, None, False, 3),
            scheduled(1, a, b),
            MatchIn(1, "playoff", "completed", a, b, 2, 0, a, None, False, 3),
        ]
        for row in standings([a, b], ignored, current_round=1):
            self.assertEqual(
                (row.played, row.points, row.game_wins, row.game_losses, row.byes),
                (0, 0, 0, 0, 0),
            )

    def test_matches_with_unknown_teams_do_not_crash(self) -> None:
        rows = by_team(standings([1], [played(1, 1, 99, 2, 0)]))
        self.assertEqual(rows[1].wins, 1)
        self.assertEqual(set(rows), {1})


class OrderingTest(SimpleTestCase):
    def test_withdrawn_ranked_below_active(self) -> None:
        a, b, c = 1, 2, 3
        matches = [played(1, a, b, 2, 0), played(2, a, c, 2, 0), played(3, b, c, 2, 0)]
        rows = standings([a, b, c], matches, withdrawn=[a])
        self.assertEqual(order(rows), [b, c, a])
        self.assertEqual([r.rank for r in rows], [1, 2, 3])
        self.assertTrue(by_team(rows)[a].withdrawn)
        self.assertEqual(by_team(rows)[a].points, 4)
        self.assertEqual(by_team(rows)[b].game_losses, 2)

    def test_withdrawn_sorted_among_themselves(self) -> None:
        a, b, c = 1, 2, 3
        matches = [played(1, a, b, 2, 0), played(2, b, c, 2, 0)]
        rows = standings(
            [a, b, c], matches, withdrawn=[a, b], tiebreakers=["head_to_head"]
        )
        self.assertEqual(order(rows), [c, a, b])

    def test_game_wins_tiebreaker(self) -> None:
        p, x, y, q = 1, 2, 3, 4
        matches = [
            played(1, x, p, 2, 1),
            played(1, y, q, 2, 0),
            played(2, x, q, 1, 2),
            played(2, y, p, 0, 2),
        ]
        rows = standings(
            [p, x, y, q],
            matches,
            points_model="three_one_zero",
            tiebreakers=["game_diff", "game_wins"],
        )
        table = by_team(rows)
        self.assertEqual({r.points for r in rows}, {3})
        self.assertEqual((table[x].game_diff, table[y].game_diff), (0, 0))
        self.assertEqual(order(rows), [p, x, y, q])
        self.assertEqual(table[x].tiebreak["game_wins"], 3.0)

    def test_h2h_only_when_all_pairs_met(self) -> None:
        a, b, c, d, e = ids_where(
            5, lambda a, b, c, d, e: coin_rank([a, b, c]) == [c, b, a]
        )
        matches = [
            played(1, a, b, 1, 0, 1),
            played(1, b, d, 1, 0, 1),
            played(1, c, e, 1, 0, 1),
        ]
        rows = standings(
            [a, b, c, d, e],
            matches,
            format=SWISS,
            tiebreakers=["head_to_head", "coin_flip_seed"],
        )
        self.assertEqual(order(rows)[:3], [c, b, a])
        pair = standings(
            [a, b, d],
            [played(1, a, b, 1, 0, 1), played(2, b, d, 1, 0, 1)],
            format=SWISS,
            tiebreakers=["head_to_head", "coin_flip_seed"],
        )
        self.assertEqual(order(pair), [a, b, d])

    def test_two_team_tie_without_meeting_skips_h2h(self) -> None:
        a, b, c, d = ids_where(4, lambda a, b, c, d: coin_rank([a, b]) == [b, a])
        matches = [played(1, a, c, 1, 0, 1), played(1, b, d, 1, 0, 1)]
        rows = standings(
            [a, b, c, d], matches, format=SWISS, tiebreakers=["head_to_head"]
        )
        self.assertEqual(order(rows)[:2], [b, a])

    def test_h2h_split_restarts_list_for_subgroup(self) -> None:
        a, b, c, d = ids_where(4, lambda a, b, c, d: coin_rank([b, c]) == [c, b])
        matches = [
            played(1, a, b, 2, 0),
            played(2, a, c, 2, 1),
            played(3, b, c, 2, 1),
            played(1, d, a, 2, 0),
            played(2, b, d, 2, 0),
            played(3, c, d, 2, 0),
        ]
        rows = standings(
            [a, b, c, d], matches, tiebreakers=["head_to_head", "coin_flip_seed"]
        )
        self.assertEqual([by_team(rows)[t].points for t in (a, b, c, d)], [4, 4, 4, 2])
        self.assertEqual(order(rows), [a, b, c, d])

    def test_h2h_mini_league_under_each_points_model(self) -> None:
        x, y, z = ids_where(3, lambda x, y, z: coin_rank([x, y]) == [y, x])
        matches = [
            played(1, x, y, 2, 0),
            played(2, y, x, 2, 1),
            played(1, z, x, 2, 0),
            played(2, z, y, 2, 1),
        ]
        tbs = ["head_to_head", "coin_flip_seed"]
        gp = standings([x, y, z], matches, tiebreakers=tbs, format=DRR)
        self.assertEqual([by_team(gp)[t].points for t in (x, y, z)], [3, 3, 4])
        self.assertEqual(order(gp), [z, x, y])
        tz = standings(
            [x, y, z],
            matches,
            tiebreakers=tbs,
            format=DRR,
            points_model="three_one_zero",
        )
        self.assertEqual([by_team(tz)[t].points for t in (x, y, z)], [3, 3, 6])
        self.assertEqual(order(tz), [z, y, x])

    def test_sonneborn_berger_per_match_double_rr(self) -> None:
        a, b, c = 1, 2, 3
        matches = [
            played(1, a, b, 2, 0, 2),
            played(4, b, a, 0, 2, 2),
            played(2, a, c, 1, 1, 2),
            played(5, c, a, 1, 1, 2),
            played(3, b, c, 2, 0, 2),
            played(6, c, b, 2, 0, 2),
        ]
        rows = by_team(
            standings([a, b, c], matches, format=DRR, tiebreakers=["buchholz_or_sb"])
        )
        self.assertEqual({t: r.points for t, r in rows.items()}, {a: 6, b: 2, c: 4})
        self.assertEqual(
            {t: r.tiebreak["buchholz_or_sb"] for t, r in rows.items()},
            {a: 8.0, b: 4.0, c: 8.0},
        )

    def test_byes_excluded_from_h2h_and_sb(self) -> None:
        a, b, c = 1, 2, 3
        matches = [
            bye(1, a, 2),
            bye(2, b, 2),
            bye(3, c, 2),
            played(2, a, c, 1, 1, 2),
            played(1, b, c, 1, 1, 2),
            played(3, a, b, 1, 1, 2),
        ]
        rows = standings(
            [a, b, c],
            matches,
            tiebreakers=["head_to_head", "buchholz_or_sb", "coin_flip_seed"],
            current_round=3,
        )
        table = by_team(rows)
        for team in (a, b, c):
            self.assertEqual(table[team].points, 4)
            self.assertEqual(table[team].byes, 1)
            self.assertEqual(table[team].tiebreak["head_to_head"], 2.0)
            self.assertEqual(table[team].tiebreak["buchholz_or_sb"], 4.0)
        self.assertEqual(order(rows), coin_rank([a, b, c]))

    def test_buchholz_virtual_opponent_for_bye(self) -> None:
        t1, t2, t3, t4, t5, t6, t7 = range(1, 8)
        matches = [
            bye(1, t7, 1),
            played(1, t1, t4, 1, 0, 1),
            played(1, t2, t5, 1, 0, 1),
            played(1, t3, t6, 1, 0, 1),
            bye(2, t6, 1),
            played(2, t1, t2, 1, 0, 1),
            played(2, t3, t7, 1, 0, 1),
            played(2, t4, t5, 1, 0, 1),
            bye(3, t5, 1),
            played(3, t3, t1, 1, 0, 1),
            played(3, t2, t7, 1, 0, 1),
            played(3, t6, t4, 1, 0, 1),
        ]
        rows = by_team(
            standings(
                range(1, 8),
                matches,
                format=SWISS,
                tiebreakers=["buchholz_or_sb", "game_diff", "head_to_head"],
                current_round=3,
            )
        )
        self.assertEqual([rows[t].points for t in range(1, 8)], [2, 2, 3, 1, 1, 2, 1])
        self.assertEqual(
            [rows[t].tiebreak["buchholz_or_sb"] for t in range(1, 8)],
            [6.0, 4.0, 5.0, 5.0, 4.0, 6.0, 6.0],
        )


class ByeCreditTest(SimpleTestCase):
    def _rr_matches(self, teams: list[int], bo: int) -> list[MatchIn]:
        matches: list[MatchIn] = []
        for idx, rnd in enumerate(round_robin(teams, double=False), start=1):
            for pair in rnd:
                if pair.b is None:
                    matches.append(bye(idx, pair.a, bo))
                else:
                    matches.append(scheduled(idx, pair.a, pair.b, bo))
        return matches

    def test_odd_rr_round1_exactly_one_bye_credit(self) -> None:
        teams = list(range(1, 8))
        matches = self._rr_matches(teams, 1)
        rows = standings(teams, matches, current_round=1)
        self.assertEqual(sum(r.byes for r in rows), 1)
        self.assertEqual(sum(r.played for r in rows), 1)
        full = standings(teams, matches, current_round=7)
        self.assertEqual([r.byes for r in full], [1] * 7)

    def test_withdrawn_team_future_bye_never_credited(self) -> None:
        teams = list(range(1, 8))
        matches = self._rr_matches(teams, 1)
        round4_bye = next(m for m in matches if m.round == 4 and m.team_b is None)
        rows = by_team(
            standings(teams, matches, current_round=2, withdrawn=[round4_bye.team_a])
        )
        self.assertEqual(rows[round4_bye.team_a].byes, 0)

    def test_empty_division_table_is_complete_and_deterministic(self) -> None:
        teams = [21, 22, 23, 24, 25]
        matches = self._rr_matches(teams, 2)
        bye_team = next(m.team_a for m in matches if m.round == 1 and m.team_b is None)
        tbs = ["head_to_head", "game_diff", "buchholz_or_sb"]
        rows = standings(teams, matches, current_round=1, tiebreakers=tbs)
        self.assertEqual(sorted(order(rows)), teams)
        self.assertEqual([r.rank for r in rows], [1, 2, 3, 4, 5])
        self.assertEqual(rows[0].team_id, bye_team)
        self.assertEqual(
            (rows[0].points, rows[0].byes, rows[0].played, rows[0].game_wins),
            (2, 1, 1, 2),
        )
        rest = [r for r in rows if r.team_id != bye_team]
        for row in rest:
            self.assertEqual(
                (row.played, row.points, row.byes, row.game_wins, row.game_losses),
                (0, 0, 0, 0, 0),
            )
        self.assertEqual(order(rest), coin_rank(t for t in teams if t != bye_team))
        rng = random.Random(5)
        for _ in range(5):
            t2, m2 = teams[:], matches[:]
            rng.shuffle(t2)
            rng.shuffle(m2)
            self.assertEqual(standings(t2, m2, current_round=1, tiebreakers=tbs), rows)
