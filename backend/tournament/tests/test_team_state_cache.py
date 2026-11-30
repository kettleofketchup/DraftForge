from collections.abc import Callable

from cacheops import cached_as
from cacheops.invalidation import invalidate_model
from django.db import models
from django.test import TransactionTestCase
from django.utils import timezone

from app.models import CustomUser
from league.models import League, LeagueUser
from org.models import Organization, OrgUser
from tournament.models import (
    Game,
    Team,
    TeamDropinMember,
    TeamLeagueUser,
    TeamLeftMember,
    TeamMember,
    Tournament,
)
from user.tests.test_cacheops_integration import _redis_reachable

RELATIONS: tuple[tuple[str, str], ...] = (
    ("members", "teams_as_member"),
    ("dropin_members", "teams_as_dropin"),
    ("left_members", "teams_as_left"),
    ("league_users", "teams"),
)


class TeamStateCacheTests(TransactionTestCase):
    def setUp(self) -> None:
        self.assertTrue(_redis_reachable())
        for model in (
            Team,
            Tournament,
            CustomUser,
            LeagueUser,
            TeamMember,
            TeamDropinMember,
            TeamLeftMember,
            TeamLeagueUser,
        ):
            invalidate_model(model)

    def test_direct_member_add_invalidates_live_team_and_tournament_cache(self) -> None:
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

    def test_roster_mutations_invalidate_cached_relation_queries(self) -> None:
        org = Organization.objects.create(name="Roster cache")
        league = League.objects.create(name="Roster cache", organization=org)
        tournament = Tournament.objects.create(
            name="Roster cache", date_played=timezone.now(), league=league
        )
        team = Team.objects.create(name="Roster cache", tournament=tournament)
        other = Team.objects.create(name="Roster cache other", tournament=tournament)
        Game.objects.create(tournament=tournament, radiant_team=team, dire_team=other)
        player = CustomUser.objects.create_user(username="roster_cache_player")
        league_user = LeagueUser.objects.create(
            league=league,
            user=player,
            org_user=OrgUser.objects.create(organization=org, user=player),
        )

        for field, reverse_name in RELATIONS:
            obj: models.Model = league_user if field == "league_users" else player
            obj_model = type(obj)

            def forward() -> list[int]:
                return sorted(
                    row.pk for row in getattr(Team.objects.get(pk=team.pk), field).all()
                )

            def backward() -> list[int]:
                return sorted(
                    row.pk
                    for row in getattr(
                        obj_model.objects.get(pk=obj.pk), reverse_name
                    ).all()
                )

            def filtered() -> list[int]:
                return sorted(
                    Team.objects.filter(**{field: obj}).values_list("pk", flat=True)
                )

            def expect(present: bool) -> None:
                self.assertEqual(forward(), [obj.pk] if present else [])
                self.assertEqual(backward(), [team.pk] if present else [])
                self.assertEqual(filtered(), [team.pk] if present else [])
                with self.assertNumQueries(0):
                    forward()
                    backward()
                    filtered()

            for reverse in (False, True):

                def manager() -> models.Manager:
                    if reverse:
                        return getattr(obj_model.objects.get(pk=obj.pk), reverse_name)
                    return getattr(Team.objects.get(pk=team.pk), field)

                target = team if reverse else obj
                steps: tuple[tuple[str, Callable[[], None], bool], ...] = (
                    ("add", lambda: manager().add(target), True),
                    ("remove", lambda: manager().remove(target), False),
                    ("set", lambda: manager().set([target]), True),
                    ("set-empty", lambda: manager().set([]), False),
                    ("set-clear", lambda: manager().set([target], clear=True), True),
                    ("clear", lambda: manager().clear(), False),
                )
                expect(False)
                for name, operation, present in steps:
                    with self.subTest(field=field, reverse=reverse, operation=name):
                        operation()
                        expect(present)
