from django.db import transaction
from django.db.models import ProtectedError, RestrictedError
from django.test import TestCase
from django.utils import timezone

from seasons.models import (
    Division,
    RescheduleProposal,
    Season,
    SeasonGame,
    SeasonLog,
    SeasonMatch,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.tests.fixtures import (
    make_match,
    make_org_league,
    make_org_member,
    make_season,
    make_team,
)


class SeasonDeletionTests(TestCase):
    def setUp(self) -> None:
        self.org, self.league = make_org_league()
        self.season = make_season(self.league, status="regular_season")
        self.captain_a = make_org_member(self.org)
        self.captain_b = make_org_member(self.org)
        self.team_a = make_team(self.season, self.captain_a)
        self.team_b = make_team(self.season, self.captain_b)
        self.match = make_match(
            self.season,
            self.team_a,
            self.team_b,
            status="completed",
            team_a_wins=2,
            winner=self.team_a,
        )
        for number in (1, 2):
            SeasonGame.objects.create(
                match=self.match, number=number, winner=self.team_a
            )
        playoff = make_match(
            self.season, self.team_a, None, stage="playoff", status="scheduled"
        )
        self.match.next_match = playoff
        self.match.next_slot = "a"
        self.match.save()
        RescheduleProposal.objects.create(
            match=playoff, proposed_by_team=self.team_a, proposed_at=timezone.now()
        )
        SeasonLog.objects.create(
            season=self.season,
            actor=self.captain_a,
            action="match_confirmed",
            target_team=self.team_a,
        )

    def _assert_no_season_rows(self) -> None:
        for model in (
            Season,
            Division,
            SeasonTeam,
            SeasonTeamMember,
            SeasonMatch,
            SeasonGame,
            RescheduleProposal,
            SeasonLog,
        ):
            self.assertFalse(model.objects.exists(), model.__name__)

    def test_delete_league_with_matches_and_games_succeeds(self) -> None:
        self.league.delete()
        self._assert_no_season_rows()

    def test_delete_cancelled_season_with_results_succeeds(self) -> None:
        self.season.status = "cancelled"
        self.season.save()
        self.season.delete()
        self._assert_no_season_rows()

    def test_delete_division_with_teams_fails(self) -> None:
        division = self.season.divisions.get(is_default=True)
        with self.assertRaises(RestrictedError), transaction.atomic():
            division.delete()

    def test_delete_team_with_matches_fails(self) -> None:
        with self.assertRaises(RestrictedError), transaction.atomic():
            self.team_b.delete()

    def test_raw_orm_user_delete_with_member_row_protected(self) -> None:
        with self.assertRaises(ProtectedError), transaction.atomic():
            self.captain_b.delete()
