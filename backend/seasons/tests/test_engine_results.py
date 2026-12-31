from django.test import SimpleTestCase

from seasons.engine.results import InvalidResult, validate_games

A, B, C = 11, 22, 33


def check(games: list[int], best_of: int, stage: str = "regular") -> tuple:
    return validate_games(games, A, B, best_of, stage=stage)


class ValidateGamesTest(SimpleTestCase):
    def test_bo3_valid_2_0_2_1(self) -> None:
        self.assertEqual(check([A, A], 3), (2, 0, A))
        self.assertEqual(check([A, B, B], 3), (1, 2, B))
        self.assertEqual(check([B, A, A], 3), (2, 1, A))

    def test_bo3_invalid_after_clinch(self) -> None:
        for games in ([A, A, B], [A, A, A], [A], [A, B], []):
            with self.subTest(games=games), self.assertRaises(InvalidResult):
                check(games, 3)

    def test_bo2_exactly_two_games(self) -> None:
        self.assertEqual(check([A, A], 2), (2, 0, A))
        self.assertEqual(check([B, B], 2), (0, 2, B))
        self.assertEqual(check([A, B], 2), (1, 1, None))
        for games in ([A], [A, B, A], []):
            with self.subTest(games=games), self.assertRaises(InvalidResult):
                check(games, 2)

    def test_bo1(self) -> None:
        self.assertEqual(check([B], 1), (0, 1, B))
        for games in ([A, B], [A, A], []):
            with self.subTest(games=games), self.assertRaises(InvalidResult):
                check(games, 1)

    def test_bo5_playoff(self) -> None:
        self.assertEqual(check([A, B, A, B, A], 5, "playoff"), (3, 2, A))
        self.assertEqual(check([B, B, B], 5, "playoff"), (0, 3, B))
        with self.assertRaises(InvalidResult):
            check([A, A, A, B], 5, "playoff")
        with self.assertRaises(InvalidResult):
            check([A, A, B, B], 5, "playoff")

    def test_winner_must_be_team(self) -> None:
        with self.assertRaises(InvalidResult):
            check([A, C], 2)
        with self.assertRaises(InvalidResult):
            check([C], 1)

    def test_playoff_no_draw(self) -> None:
        with self.assertRaises(InvalidResult):
            check([A, B], 2, "playoff")
        with self.assertRaises(InvalidResult):
            check([A, A], 2, "playoff")

    def test_invalid_result_is_value_error(self) -> None:
        self.assertTrue(issubclass(InvalidResult, ValueError))
