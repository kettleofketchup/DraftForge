from cacheops import cached_as
from django.test import TransactionTestCase
from django.utils import timezone

from app.models import CustomUser
from tournament.models import Team, Tournament
from user.tests.test_cacheops_integration import _redis_reachable


class TeamStateCacheTests(TransactionTestCase):
    def test_direct_member_add_invalidates_live_team_and_tournament_cache(self) -> None:
        self.assertTrue(_redis_reachable())
        tournament = Tournament.objects.create(
            name="Live cache", date_played=timezone.now()
        )
        team = Team.objects.create(name="Live cache", tournament=tournament)
        player = CustomUser.objects.create_user(username="live_cache_player")

        @cached_as(Team, extra=f"recorded-team-{team.pk}")
        def roster_from_team() -> list[int]:
            return list(
                team.members.nocache().order_by("pk").values_list("pk", flat=True)
            )

        @cached_as(Tournament, extra=f"recorded-tournament-{tournament.pk}")
        def roster_from_tournament() -> list[int]:
            return list(
                team.members.nocache().order_by("pk").values_list("pk", flat=True)
            )

        self.assertEqual(roster_from_team(), [])
        self.assertEqual(roster_from_tournament(), [])
        team.members.add(player)
        self.assertEqual(roster_from_team(), [player.pk])
        self.assertEqual(roster_from_tournament(), [player.pk])
