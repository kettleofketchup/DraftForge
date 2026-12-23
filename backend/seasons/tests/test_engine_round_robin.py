from collections import Counter
from itertools import combinations

from django.test import SimpleTestCase

from seasons.engine.round_robin import round_robin
from seasons.engine.types import Pair

SIZES = range(2, 18)
A, B, C, D = 1, 2, 3, 4


def _pairs(n: int, *, double: bool) -> list[list[Pair]]:
    return round_robin(list(range(1, n + 1)), double=double)


class RoundRobinPropertyTest(SimpleTestCase):
    def test_every_pair_meets_once_or_twice(self) -> None:
        for double in (False, True):
            for n in SIZES:
                with self.subTest(n=n, double=double):
                    met = Counter(
                        frozenset((p.a, p.b))
                        for rnd in _pairs(n, double=double)
                        for p in rnd
                        if p.b is not None
                    )
                    expected = {
                        frozenset(pair): 2 if double else 1
                        for pair in combinations(range(1, n + 1), 2)
                    }
                    self.assertEqual(dict(met), expected)

    def test_no_team_twice_per_round(self) -> None:
        for double in (False, True):
            for n in SIZES:
                for rnd in _pairs(n, double=double):
                    seen = [t for p in rnd for t in (p.a, p.b) if t is not None]
                    self.assertEqual(len(seen), len(set(seen)), (n, double))
                    self.assertEqual(set(seen), set(range(1, n + 1)), (n, double))

    def test_one_bye_per_round_odd(self) -> None:
        for double in (False, True):
            for n in SIZES:
                for rnd in _pairs(n, double=double):
                    byes = sum(1 for p in rnd if p.b is None)
                    self.assertEqual(byes, n % 2, (n, double))

    def test_round_count(self) -> None:
        for n in SIZES:
            single = n - 1 if n % 2 == 0 else n
            self.assertEqual(len(_pairs(n, double=False)), single)
            self.assertEqual(len(_pairs(n, double=True)), 2 * single)

    def test_team_a_never_none(self) -> None:
        for double in (False, True):
            for n in SIZES:
                for rnd in _pairs(n, double=double):
                    for p in rnd:
                        self.assertIsNotNone(p.a)

    def test_side_balance(self) -> None:
        for double in (False, True):
            for n in SIZES:
                home: Counter[int] = Counter()
                away: Counter[int] = Counter()
                for rnd in _pairs(n, double=double):
                    for p in rnd:
                        if p.b is None:
                            continue
                        home[p.a] += 1
                        away[p.b] += 1
                for team in range(1, n + 1):
                    diff = abs(home[team] - away[team])
                    with self.subTest(n=n, double=double, team=team):
                        if double or n % 2 == 1:
                            self.assertEqual(diff, 0)
                        else:
                            self.assertLessEqual(diff, 1)

    def test_double_is_single_then_swapped(self) -> None:
        for n in SIZES:
            single = _pairs(n, double=False)
            double = _pairs(n, double=True)
            self.assertEqual(double[: len(single)], single)
            for first, second in zip(single, double[len(single) :], strict=True):
                swapped = [Pair(p.b, p.a) if p.b is not None else p for p in first]
                self.assertEqual(second, swapped)

    def test_empty_and_single_team(self) -> None:
        self.assertEqual(round_robin([], double=False), [])
        self.assertEqual(round_robin([7], double=False), [[Pair(7, None)]])

    def test_input_order_is_respected_not_sorted(self) -> None:
        self.assertEqual(
            round_robin([D, C, B, A], double=False)[0], [Pair(D, A), Pair(C, B)]
        )


class RoundRobinGoldenTest(SimpleTestCase):
    def test_four_teams_golden(self) -> None:
        self.assertEqual(
            round_robin([A, B, C, D], double=False),
            [
                [Pair(A, D), Pair(B, C)],
                [Pair(C, A), Pair(D, B)],
                [Pair(A, B), Pair(C, D)],
            ],
        )

    def test_three_teams_bye_normalized(self) -> None:
        self.assertEqual(
            round_robin([A, B, C], double=False),
            [
                [Pair(A, None), Pair(B, C)],
                [Pair(C, A), Pair(B, None)],
                [Pair(A, B), Pair(C, None)],
            ],
        )
