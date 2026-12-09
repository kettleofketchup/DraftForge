from contextlib import ExitStack
from unittest.mock import patch

from django.test import TestCase, override_settings

from app.models import CustomUser
from org.models import Organization
from steam.mocks.mock_match_generator import generate_mock_matches_for_tournament
from steam.models import Match
from tests.data.organizations import DTX_ORG
from tests.data.tournaments import (
    ACTIVITY_BRACKET_CONFIG,
    AUTH_MATRIX_COMPLETED_BRACKET_CONFIG,
    AUTH_MATRIX_PENDING_BRACKET_CONFIG,
    BRACKET_TEST_CONFIGS,
    COMPLETED_BRACKET_CONFIG,
    PARTIAL_BRACKET_CONFIG,
    PENDING_BRACKET_CONFIG,
)
from tests.populate.activity import populate_activity_bracket_data
from tests.populate.auth_matrix import populate_auth_matrix_data
from tests.populate.organizations import populate_organizations_and_leagues
from tests.populate.steam import populate_steam_matches
from tests.populate.tournaments import create_dynamic_tournament
from tests.populate.utils import ensure_org_user
from tournament.models import Game, Tournament


def _force_dire_and_minimum_stats() -> ExitStack:
    stack = ExitStack()
    stack.enter_context(
        patch(
            "steam.mocks.mock_match_generator.random.choice",
            side_effect=lambda choices: choices[-1],
        )
    )
    stack.enter_context(
        patch(
            "steam.mocks.mock_match_generator.random.randint",
            side_effect=lambda low, high: low,
        )
    )
    stack.enter_context(
        patch("steam.mocks.mock_match_generator.random.uniform", return_value=1.0)
    )
    return stack


def _assert_completed_games_consistent(
    test: TestCase, tournament: Tournament, completed_count: int
) -> list[Game]:
    games = list(tournament.games.filter(status="completed").order_by("gameid"))
    test.assertEqual(len(games), completed_count)
    for game in games:
        with test.subTest(tournament=tournament.name, game=game.gameid):
            match = Match.objects.get(match_id=game.gameid)
            test.assertEqual(
                game.winning_team_id,
                game.radiant_team_id if match.radiant_win else game.dire_team_id,
            )
            test.assertEqual(match.players.count(), 10)
            for team, radiant in ((game.radiant_team, True), (game.dire_team, False)):
                players = (
                    match.players.filter(player_slot__lt=128)
                    if radiant
                    else match.players.filter(player_slot__gte=128)
                )
                test.assertSetEqual(
                    set(players.values_list("user_id", flat=True)),
                    set(team.members.values_list("pk", flat=True)),
                )
                carry = players.get(player_slot=0 if radiant else 128)
                test.assertEqual(
                    carry.gold_per_min, 550 if radiant == match.radiant_win else 450
                )
            for target_id, slot, team_id in (
                (game.next_game_id, game.next_game_slot, game.winning_team_id),
                (
                    game.loser_next_game_id,
                    game.loser_next_game_slot,
                    game.dire_team_id if match.radiant_win else game.radiant_team_id,
                ),
            ):
                if target_id:
                    target = tournament.games.get(pk=target_id)
                    test.assertEqual(getattr(target, f"{slot}_team_id"), team_id)
    return games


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
        with _force_dire_and_minimum_stats():
            populate_auth_matrix_data(force=True)

        tournament = Tournament.objects.get(pk=AUTH_MATRIX_COMPLETED_BRACKET_CONFIG.pk)
        games = _assert_completed_games_consistent(self, tournament, 6)
        self.assertEqual(
            {game.winning_team_id == game.radiant_team_id for game in games},
            {True, False},
        )
        self.assertEqual(games[-1].winning_team_id, games[-1].radiant_team_id)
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


@override_settings(CACHEOPS_ENABLED=False)
class DtxBracketWinnerCoverageTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        populate_organizations_and_leagues(force=True)
        for index in range(20):
            CustomUser.objects.create(
                username=f"dtx_winner_coverage_{index}",
                steamid=76561197960265728 + 20000 + index,
            )
        for config in BRACKET_TEST_CONFIGS:
            create_dynamic_tournament(config, force=True)

    def test_completed_and_partial_fixtures_each_cover_both_sides(self) -> None:
        with _force_dire_and_minimum_stats():
            populate_steam_matches(force=True)

        for config in (COMPLETED_BRACKET_CONFIG, PARTIAL_BRACKET_CONFIG):
            tournament = Tournament.objects.get(pk=config.pk)
            self.assertEqual(tournament.games.count(), 6)
            games = _assert_completed_games_consistent(
                self, tournament, config.completed_game_count or 0
            )
            self.assertEqual(
                {game.winning_team_id == game.radiant_team_id for game in games},
                {True, False},
                config.name,
            )
        completed = Tournament.objects.get(pk=COMPLETED_BRACKET_CONFIG.pk)
        grand_final = completed.games.get(bracket_type="grand_finals")
        self.assertEqual(grand_final.winning_team_id, grand_final.radiant_team_id)

        partial = Tournament.objects.get(pk=PARTIAL_BRACKET_CONFIG.pk)
        self.assertFalse(
            partial.games.filter(status="pending", winning_team__isnull=False).exists()
        )
        pending = Tournament.objects.get(pk=PENDING_BRACKET_CONFIG.pk)
        self.assertFalse(pending.games.exclude(status="pending").exists())


@override_settings(CACHEOPS_ENABLED=False)
class ActivityBracketWinnerCoverageTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        populate_organizations_and_leagues(force=True)
        organization = Organization.objects.get(pk=DTX_ORG.pk)
        for index in range(20):
            user = CustomUser.objects.create(
                username=f"activity_winner_coverage_{index}",
                steamid=76561197960265728 + 30000 + index,
            )
            ensure_org_user(user, organization)

    def test_live_draft_pairing_is_pinned(self) -> None:
        with _force_dire_and_minimum_stats():
            populate_activity_bracket_data(force=True)

        tournament = Tournament.objects.get(pk=ACTIVITY_BRACKET_CONFIG.pk)
        teams = list(tournament.teams.all()[:4])
        games = _assert_completed_games_consistent(self, tournament, 2)
        self.assertEqual(
            [game.winning_team_id for game in games], [teams[0].pk, teams[2].pk]
        )
        live = tournament.games.get(bracket_type="winners", round=2, status="pending")
        self.assertEqual(
            (live.radiant_team_id, live.dire_team_id), (teams[0].pk, teams[2].pk)
        )
