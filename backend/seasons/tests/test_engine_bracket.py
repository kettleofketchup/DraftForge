from django.test import SimpleTestCase

from seasons.engine.bracket import bracket_positions, bracket_rounds


class BracketPositionsTest(SimpleTestCase):
    def test_positions_2_4_8(self) -> None:
        self.assertEqual(bracket_positions(2), [(1, 2)])
        self.assertEqual(bracket_positions(4), [(1, 4), (2, 3)])
        self.assertEqual(bracket_positions(8), [(1, 8), (4, 5), (2, 7), (3, 6)])

    def test_every_seed_once_and_pairs_sum_to_size_plus_one(self) -> None:
        for size in (2, 4, 8, 16):
            with self.subTest(size=size):
                pairs = bracket_positions(size)
                seeds = sorted(s for pair in pairs for s in pair)
                self.assertEqual(seeds, list(range(1, size + 1)))
                self.assertTrue(all(a + b == size + 1 for a, b in pairs))

    def test_rounds(self) -> None:
        self.assertEqual([bracket_rounds(n) for n in (2, 4, 8)], [1, 2, 3])

    def test_rejects_non_power_of_two(self) -> None:
        for size in (0, 1, 3, 6):
            with self.subTest(size=size), self.assertRaises(ValueError):
                bracket_positions(size)
