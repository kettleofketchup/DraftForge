from unittest.mock import patch

from django.test import TestCase, override_settings

from app.models import CustomUser
from steam.mocks.mock_match_generator import generate_mock_matches_for_tournament
from steam.models import Match
from tests.data.tournaments import (
    AUTH_MATRIX_COMPLETED_BRACKET_CONFIG,
    AUTH_MATRIX_PENDING_BRACKET_CONFIG,
)
from tests.populate.auth_matrix import populate_auth_matrix_data
from tournament.models import Tournament


@override_settings(CACHEOPS_ENABLED=False)
class AuthMatrixWinnerCoverageTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        for index in range(20):
            CustomUser.objects.create(
                username=f"winner_coverage_{index}",
                steamid=76561197960265728 + 10000 + index,
            )

    def test_completed_fixture_covers_both_sides_with_consistent_bracket_and_stats(
        self,
    ) -> None:
        with (
            patch(
                "steam.mocks.mock_match_generator.random.choice",
                side_effect=lambda choices: choices[-1],
            ),
            patch(
                "steam.mocks.mock_match_generator.random.randint",
                side_effect=lambda low, high: low,
            ),
            patch("steam.mocks.mock_match_generator.random.uniform", return_value=1.0),
        ):
            populate_auth_matrix_data(force=True)

        tournament = Tournament.objects.get(pk=AUTH_MATRIX_COMPLETED_BRACKET_CONFIG.pk)
        games = list(tournament.games.order_by("gameid"))
        self.assertEqual(len(games), 6)
        self.assertEqual(
            {game.winning_team_id == game.radiant_team_id for game in games},
            {True, False},
        )
        self.assertEqual(games[-1].winning_team_id, games[-1].radiant_team_id)
        for game in games:
            with self.subTest(game=game.gameid):
                match = Match.objects.get(match_id=game.gameid)
                self.assertEqual(game.status, "completed")
                self.assertEqual(
                    game.winning_team_id,
                    game.radiant_team_id if match.radiant_win else game.dire_team_id,
                )
                self.assertEqual(match.players.count(), 10)
                for team, radiant in (
                    (game.radiant_team, True),
                    (game.dire_team, False),
                ):
                    players = (
                        match.players.filter(player_slot__lt=128)
                        if radiant
                        else match.players.filter(player_slot__gte=128)
                    )
                    self.assertSetEqual(
                        set(players.values_list("user_id", flat=True)),
                        set(team.members.values_list("pk", flat=True)),
                    )
                    carry = players.get(player_slot=0 if radiant else 128)
                    self.assertEqual(
                        carry.gold_per_min, 550 if radiant == match.radiant_win else 450
                    )
                for target_id, slot, team_id in (
                    (game.next_game_id, game.next_game_slot, game.winning_team_id),
                    (
                        game.loser_next_game_id,
                        game.loser_next_game_slot,
                        game.dire_team_id
                        if match.radiant_win
                        else game.radiant_team_id,
                    ),
                ):
                    if target_id:
                        target = tournament.games.get(pk=target_id)
                        self.assertEqual(getattr(target, f"{slot}_team_id"), team_id)
        pending = Tournament.objects.get(pk=AUTH_MATRIX_PENDING_BRACKET_CONFIG.pk)
        self.assertEqual(pending.games.count(), 6)
        self.assertFalse(pending.games.exclude(status="pending").exists())
        self.assertFalse(pending.games.filter(winning_team__isnull=False).exists())

    def test_generator_applies_explicit_winners_through_grand_final_reset(self) -> None:
        populate_auth_matrix_data(force=True)
        tournament = Tournament.objects.get(pk=AUTH_MATRIX_COMPLETED_BRACKET_CONFIG.pk)
        with patch(
            "steam.mocks.mock_match_generator.random.choice",
            side_effect=lambda choices: choices[-1],
        ):
            matches = generate_mock_matches_for_tournament(
                tournament,
                radiant_win_pattern=(True, False, True, False, True, False, True),
            )
        self.assertEqual(
            [match["result"]["radiant_win"] for match in matches],
            [True, False, True, False, True, False, True],
        )
        self.assertEqual(
            [player["account_id"] for player in matches[5]["result"]["players"]],
            [player["account_id"] for player in matches[6]["result"]["players"]],
        )

    def test_short_pattern_leaves_remaining_winners_random(self) -> None:
        populate_auth_matrix_data(force=True)
        tournament = Tournament.objects.get(pk=AUTH_MATRIX_COMPLETED_BRACKET_CONFIG.pk)
        with patch(
            "steam.mocks.mock_match_generator.random.choice",
            side_effect=lambda choices: choices[-1],
        ):
            matches = generate_mock_matches_for_tournament(
                tournament, radiant_win_pattern=(True,)
            )
        self.assertEqual(
            [match["result"]["radiant_win"] for match in matches],
            [True, False, False, False, False, False, False],
        )

    def test_general_generator_keeps_random_winners_by_default(self) -> None:
        populate_auth_matrix_data(force=True)
        tournament = Tournament.objects.get(pk=AUTH_MATRIX_COMPLETED_BRACKET_CONFIG.pk)
        for choice_index, expected in ((0, True), (-1, False)):
            with (
                self.subTest(expected=expected),
                patch(
                    "steam.mocks.mock_match_generator.random.choice",
                    side_effect=lambda choices: choices[choice_index],
                ),
            ):
                matches = generate_mock_matches_for_tournament(tournament)
                self.assertEqual(
                    {match["result"]["radiant_win"] for match in matches}, {expected}
                )
                self.assertEqual(len(matches), 6 if expected else 7)
