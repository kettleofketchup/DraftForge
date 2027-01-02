from collections.abc import Callable
from dataclasses import dataclass
from unittest import mock

from cacheops.conf import settings as cacheops_settings
from django.apps import apps
from django.contrib import admin
from django.db import DatabaseError, models, transaction
from django.db.models.deletion import Collector
from django.db.models.signals import post_delete, pre_delete
from django.test import RequestFactory, TestCase, TransactionTestCase
from django.utils import timezone

from app.models import CustomUser
from league.models import League, LeagueUser
from org.models import Organization, OrgUser, OrgUserGameMmr
from tournament.models import Team, TeamLog, TeamState, Tournament
from tournament.services import team_state_recording
from tournament.services.team_state_deletion import (
    TeamStateCollector,
    TeamStateDeletionQuerySet,
    delete_with_team_states,
)
from tournament.services.team_state_recording import (
    ensure_current_team_state,
    team_state_change,
)

ROUTED_ROOTS: tuple[str, ...] = (
    "app.CustomUser",
    "league.League",
    "league.LeagueUser",
    "org.OrgUser",
    "org.Organization",
    "tournament.Team",
    "tournament.Tournament",
)


@dataclass
class Fixture:
    org: Organization
    league: League
    tournament: Tournament
    captain: CustomUser
    deputy: CustomUser
    player: CustomUser
    other: CustomUser
    team: Team
    side: Team
    player_lu: LeagueUser
    other_lu: LeagueUser


class TeamStateDeletionTests(TestCase):
    seq = 0

    def build(self, *, org: Organization | None = None) -> Fixture:
        TeamStateDeletionTests.seq += 1
        n = TeamStateDeletionTests.seq
        org = org or Organization.objects.create(name=f"Deletion {n}")
        league = League.objects.create(name=f"Deletion {n}", organization=org)
        tournament = Tournament.objects.create(
            name=f"Deletion {n}", date_played=timezone.now(), league=league
        )
        captain, deputy, player, other = (
            CustomUser.objects.create_user(username=f"del_{role}_{n}")
            for role in ("captain", "deputy", "player", "other")
        )
        team = Team.objects.create(
            name=f"Main {n}", tournament=tournament, captain=captain
        )
        team.members.add(captain, deputy, player, other)
        team.deputy_captain = deputy
        team.save(update_fields=["deputy_captain"])
        lus = [
            LeagueUser.objects.create(
                league=league,
                user=user,
                org_user=OrgUser.objects.get_or_create(organization=org, user=user)[0],
            )
            for user in (player, other)
        ]
        team.league_users.add(*lus)
        side = Team.objects.create(name=f"Side {n}", tournament=tournament)
        side.members.add(player)
        side.dropin_members.add(other)
        return Fixture(
            org, league, tournament, captain, deputy, player, other, team, side, *lus
        )

    def own_directly(self, f: Fixture, owner: Organization) -> None:
        f.tournament.league = None
        f.tournament.organization = owner
        f.tournament.save()
        for team in (f.team, f.side):
            ensure_current_team_state(team)

    def states(self, team: Team) -> list[TeamState]:
        return list(
            TeamState.objects.filter(team_identity_id=team.pk).order_by("revision")
        )

    def frozen(self) -> dict[str, dict]:
        return {
            str(state.pk): state.payload for state in TeamState.objects.order_by("pk")
        }

    def assert_one_revision(
        self, team: Team, before: list[TeamState]
    ) -> dict[str, object]:
        after = self.states(team)
        self.assertEqual(len(after), len(before) + 1)
        latest = after[-1]
        self.assertEqual(latest.origin, "mutation")
        logs = TeamLog.objects.filter(team_snapshot_id=team.pk, after_state=latest)
        self.assertEqual(logs.count(), 1)
        self.assertEqual(logs.get().before_state, before[-1])
        return latest.payload

    def admin_request(self) -> object:
        request = RequestFactory().post("/admin/")
        request.user = CustomUser.objects.create_superuser(
            username=f"del_admin_{TeamStateDeletionTests.seq}", password="x"
        )
        return request

    def test_member_deletion_roots_record_one_revision(self) -> None:
        user_admin = admin.site._registry[CustomUser]
        roots: dict[str, Callable[[CustomUser], object]] = {
            "instance": lambda user: user.delete(),
            "default": lambda user: CustomUser.objects.filter(pk=user.pk).delete(),
            "base": lambda user: CustomUser._base_manager.filter(pk=user.pk).delete(),
            "admin_model": lambda user: user_admin.delete_model(
                self.admin_request(), user
            ),
            "admin_queryset": lambda user: user_admin.delete_queryset(
                self.admin_request(), CustomUser.objects.filter(pk=user.pk)
            ),
            "adapter": lambda user: delete_with_team_states(user),
        }
        for name, delete in roots.items():
            with self.subTest(root=name):
                f = self.build()
                before, side_before = self.states(f.team), self.states(f.side)
                frozen = self.frozen()
                delete(f.player)
                self.assertFalse(
                    CustomUser.objects.filter(pk=f.player_lu.user_id).exists()
                )
                payload = self.assert_one_revision(f.team, before)
                self.assertNotIn(f.player_lu.user_id, payload["member_ids"])
                self.assertNotIn(f.player_lu.pk, payload["league_user_ids"])
                self.assertEqual(payload["captain_id"], f.captain.pk)
                self.assertEqual(payload["deputy_captain_id"], f.deputy.pk)
                self.assertEqual(
                    self.assert_one_revision(f.side, side_before)["member_ids"], []
                )
                self.assertEqual({pk: self.frozen()[pk] for pk in frozen}, frozen)

    def test_captain_deletion_nulls_captain_without_succession(self) -> None:
        f = self.build()
        before = self.states(f.team)
        captain_id = f.captain.pk
        f.captain.delete()
        team = Team.objects.nocache().get(pk=f.team.pk)
        self.assertIsNone(team.captain_id)
        self.assertEqual(team.deputy_captain_id, f.deputy.pk)
        payload = self.assert_one_revision(f.team, before)
        self.assertIsNone(payload["captain_id"])
        self.assertEqual(payload["deputy_captain_id"], f.deputy.pk)
        self.assertNotIn(captain_id, payload["member_ids"])
        self.assertFalse(
            TeamLog.objects.filter(
                team_snapshot_id=f.team.pk, action="system_succession"
            ).exists()
        )

    def test_deputy_deletion_nulls_only_deputy(self) -> None:
        f = self.build()
        before = self.states(f.team)
        f.deputy.delete()
        team = Team.objects.nocache().get(pk=f.team.pk)
        self.assertEqual(team.captain_id, f.captain.pk)
        self.assertIsNone(team.deputy_captain_id)
        payload = self.assert_one_revision(f.team, before)
        self.assertEqual(payload["captain_id"], f.captain.pk)
        self.assertIsNone(payload["deputy_captain_id"])

    def test_multiple_collected_users_coalesce_per_team(self) -> None:
        f = self.build()
        before = self.states(f.team)
        CustomUser.objects.filter(pk__in=[f.captain.pk, f.player.pk]).delete()
        payload = self.assert_one_revision(f.team, before)
        self.assertEqual(payload["member_ids"], sorted([f.deputy.pk, f.other.pk]))
        self.assertIsNone(payload["captain_id"])

    def test_league_user_only_deletion_keeps_user_membership(self) -> None:
        cases: dict[str, Callable[[Fixture], object]] = {
            "instance": lambda f: f.player_lu.delete(),
            "default": lambda f: LeagueUser.objects.filter(pk=f.player_lu.pk).delete(),
            "base": lambda f: LeagueUser._base_manager.filter(
                pk=f.player_lu.pk
            ).delete(),
            "org_user": lambda f: OrgUser.objects.get(
                organization=f.org, user=f.player
            ).delete(),
            "org_user_queryset": lambda f: OrgUser.objects.filter(
                organization=f.org, user=f.player
            ).delete(),
            "org_user_admin": lambda f: admin.site._registry[OrgUser].delete_model(
                self.admin_request(),
                OrgUser.objects.get(organization=f.org, user=f.player),
            ),
        }
        for name, delete in cases.items():
            with self.subTest(root=name):
                f = self.build()
                before = self.states(f.team)
                delete(f)
                self.assertFalse(LeagueUser.objects.filter(pk=f.player_lu.pk).exists())
                payload = self.assert_one_revision(f.team, before)
                self.assertNotIn(f.player_lu.pk, payload["league_user_ids"])
                self.assertIn(f.player.pk, payload["member_ids"])
                self.assertTrue(f.team.members.filter(pk=f.player.pk).exists())

    def test_league_deletion_records_surviving_tournament_teams(self) -> None:
        for name, delete in (
            ("instance", lambda f: f.league.delete()),
            ("queryset", lambda f: League.objects.filter(pk=f.league.pk).delete()),
            ("base", lambda f: League._base_manager.filter(pk=f.league.pk).delete()),
        ):
            with self.subTest(root=name):
                f = self.build()
                before = self.states(f.team)
                delete(f)
                self.assertTrue(Tournament.objects.filter(pk=f.tournament.pk).exists())
                payload = self.assert_one_revision(f.team, before)
                self.assertEqual(payload["league_user_ids"], [])
                self.assertIsNone(payload["rating_context"]["league_id"])

    def test_organization_deletion_records_surviving_teams(self) -> None:
        for name, delete in (
            ("instance", lambda f: f.org.delete()),
            ("queryset", lambda f: Organization.objects.filter(pk=f.org.pk).delete()),
            (
                "base",
                lambda f: Organization._base_manager.filter(pk=f.org.pk).delete(),
            ),
        ):
            with self.subTest(root=name):
                f = self.build()
                before = self.states(f.team)
                delete(f)
                self.assertFalse(
                    OrgUser.objects.filter(organization_id=f.org.pk).exists()
                )
                payload = self.assert_one_revision(f.team, before)
                self.assertEqual(payload["league_user_ids"], [])
                self.assertIn(f.player.pk, payload["member_ids"])

    def test_owning_organization_deletion_records_surviving_teams(self) -> None:
        f = self.build()
        owner = Organization.objects.create(name="Direct owner")
        self.own_directly(f, owner)
        before = {team: self.states(team) for team in (f.team, f.side)}
        for states in before.values():
            self.assertEqual(
                states[-1].payload["rating_context"]["organization_id"], owner.pk
            )
        owner.delete()
        tournament = Tournament.objects.nocache().get(pk=f.tournament.pk)
        self.assertIsNone(tournament.organization_id)
        for team, states in before.items():
            with self.subTest(team=team.name):
                payload = self.assert_one_revision(team, states)
                self.assertIsNone(payload["rating_context"]["organization_id"])

    def test_org_user_deletion_records_teams_of_directly_owned_tournaments(
        self,
    ) -> None:
        f = self.build()
        org_user = OrgUser.objects.get(organization=f.org, user=f.player)
        OrgUserGameMmr.objects.create(
            org_user=org_user, game_type=f.tournament.game_type, mmr=4200
        )
        self.own_directly(f, f.org)
        before = self.states(f.side)
        player = str(f.player.pk)
        self.assertEqual(before[-1].payload["draft_mmr_by_user_id"][player], 4200)
        org_user.delete()
        payload = self.assert_one_revision(f.side, before)
        self.assertEqual(payload["draft_mmr_by_user_id"][player], 0)

    def test_empty_surviving_team_is_kept_and_recorded(self) -> None:
        f = self.build()
        loner = CustomUser.objects.create_user(username="del_loner")
        lonely = Team.objects.create(name="Lonely", tournament=f.tournament)
        lonely.members.add(loner)
        before = self.states(lonely)
        loner.delete()
        self.assertTrue(Team.objects.filter(pk=lonely.pk).exists())
        self.assertEqual(self.assert_one_revision(lonely, before)["member_ids"], [])

    def test_simultaneous_team_deletion_logs_before_only(self) -> None:
        f = self.build()
        elsewhere = Tournament.objects.create(
            name="Elsewhere", date_played=timezone.now()
        )
        survivor = Team.objects.create(name="Survivor", tournament=elsewhere)
        survivor.members.add(f.player)
        survivor_before = self.states(survivor)
        latest = {team.pk: self.states(team)[-1] for team in (f.team, f.side)}
        frozen = self.frozen()
        with transaction.atomic():
            TeamStateCollector.for_roots(
                [f.tournament, f.player], using="default"
            ).delete()
        for team_id, state in latest.items():
            self.assertFalse(Team.objects.filter(pk=team_id).exists())
            self.assertEqual(
                TeamState.objects.filter(team_identity_id=team_id).count(),
                state.revision,
            )
            log = TeamLog.objects.get(team_snapshot_id=team_id, action="team_deleted")
            self.assertEqual(log.before_state, state)
            self.assertIsNone(log.after_state)
        self.assertEqual(
            self.assert_one_revision(survivor, survivor_before)["member_ids"], []
        )
        self.assertEqual({pk: self.frozen()[pk] for pk in frozen}, frozen)

    def test_tournament_and_team_roots_route_through_adapter(self) -> None:
        for name, delete in (
            ("team", lambda f: f.team.delete()),
            ("team_base", lambda f: Team._base_manager.filter(pk=f.team.pk).delete()),
            ("tournament", lambda f: f.tournament.delete()),
            (
                "tournament_base",
                lambda f: Tournament._base_manager.filter(pk=f.tournament.pk).delete(),
            ),
        ):
            with self.subTest(root=name):
                f = self.build()
                team_id = f.team.pk
                latest = self.states(f.team)[-1]
                delete(f)
                log = TeamLog.objects.get(
                    team_snapshot_id=team_id, action="team_deleted"
                )
                self.assertEqual(log.before_state, latest)

    def test_final_state_failure_rolls_back_entire_deletion(self) -> None:
        f = self.build()
        before = self.states(f.team)
        logs = TeamLog.objects.count()
        real = team_state_recording._append_state

        def explode(observation: object, origin: str, using: str) -> TeamState:
            if origin == "mutation":
                raise DatabaseError("state write failed")
            return real(observation, origin, using)

        captain_id = f.captain.pk
        with (
            mock.patch.object(team_state_recording, "_append_state", explode),
            self.captureOnCommitCallbacks(execute=False) as callbacks,
            self.assertRaises(DatabaseError),
            transaction.atomic(),
        ):
            f.captain.delete()
        self.assertEqual(callbacks, [])
        team = Team.objects.nocache().get(pk=f.team.pk)
        self.assertEqual(team.captain_id, captain_id)
        self.assertTrue(CustomUser.objects.filter(pk=captain_id).exists())
        self.assertTrue(team.members.filter(pk=captain_id).exists())
        self.assertEqual(self.states(f.team), before)
        self.assertEqual(TeamLog.objects.count(), logs)

    def test_unsupported_collector_origins_fail_closed(self) -> None:
        f = self.build()
        lonely = CustomUser.objects.create_user(username="del_unrostered")
        roots: dict[str, Callable[[], object]] = {
            "plain_collector_user": lambda: _plain_collect([f.player]),
            "plain_collector_unrostered": lambda: _plain_collect([lonely]),
            "plain_collector_league_user": lambda: _plain_collect([f.player_lu]),
            "plain_collector_team": lambda: _plain_collect([f.side]),
            "plain_queryset_delete": lambda: models.QuerySet.delete(
                CustomUser.objects.filter(pk=f.player.pk)
            ),
        }
        for name, delete in roots.items():
            with self.subTest(origin=name):
                with self.assertRaises(RuntimeError), transaction.atomic():
                    delete()
        self.assertTrue(CustomUser.objects.filter(pk=f.player.pk).exists())
        self.assertTrue(CustomUser.objects.filter(pk=lonely.pk).exists())
        self.assertTrue(LeagueUser.objects.filter(pk=f.player_lu.pk).exists())
        self.assertTrue(Team.objects.filter(pk=f.side.pk).exists())

    def test_collector_runs_field_updates_after_pre_delete_and_records_after(
        self,
    ) -> None:
        f = self.build()
        before = self.states(f.team)
        seen: dict[str, object] = {}

        def on_pre(sender: type, instance: CustomUser, **kwargs: object) -> None:
            seen["pre_captain"] = (
                Team.objects.nocache()
                .filter(pk=f.team.pk)
                .values_list("captain_id", flat=True)[0]
            )

        def on_post(sender: type, instance: CustomUser, **kwargs: object) -> None:
            seen["post_captain"] = (
                Team.objects.nocache()
                .filter(pk=f.team.pk)
                .values_list("captain_id", flat=True)[0]
            )
            seen["post_states"] = len(self.states(f.team))

        captain_id = f.captain.pk
        pre_delete.connect(on_pre, sender=CustomUser, dispatch_uid="del_probe_pre")
        post_delete.connect(on_post, sender=CustomUser, dispatch_uid="del_probe_post")
        try:
            f.captain.delete()
        finally:
            pre_delete.disconnect(sender=CustomUser, dispatch_uid="del_probe_pre")
            post_delete.disconnect(sender=CustomUser, dispatch_uid="del_probe_post")
        self.assertEqual(seen["pre_captain"], captain_id)
        self.assertIsNone(seen["post_captain"])
        self.assertEqual(seen["post_states"], len(before))
        self.assertIsNone(self.assert_one_revision(f.team, before)["captain_id"])

    def test_nested_in_outer_owner_coalesces(self) -> None:
        f = self.build()
        before = self.states(f.team)
        with team_state_change([f.team.pk], reason="outer") as owner:
            team = Team.objects.nocache().get(pk=f.team.pk)
            team.name = "Renamed in owner"
            team.save(update_fields=["name"])
            player_id = f.player.pk
            f.player.delete()
            self.assertIsNotNone(owner)
        payload = self.assert_one_revision(f.team, before)
        self.assertEqual(payload["name"], "Renamed in owner")
        self.assertNotIn(player_id, payload["member_ids"])

    def test_unrostered_user_deletion_records_nothing(self) -> None:
        f = self.build()
        loner = CustomUser.objects.create_user(username="del_quiet")
        f.tournament.users.add(loner)
        states, logs = TeamState.objects.count(), TeamLog.objects.count()
        loner.delete()
        self.assertEqual(TeamState.objects.count(), states)
        self.assertEqual(TeamLog.objects.count(), logs)

    def test_routed_roots_cover_every_cascade_parent(self) -> None:
        targets = {
            apps.get_model(label)
            for label in ("app.CustomUser", "league.LeagueUser", "tournament.Team")
        }
        reach = set(targets)
        changed = True
        while changed:
            changed = False
            for model in apps.get_models():
                for field in model._meta.concrete_fields:
                    if (
                        field.is_relation
                        and field.remote_field.on_delete is models.CASCADE
                        and model._meta.concrete_model in reach
                        and field.related_model._meta.concrete_model not in reach
                    ):
                        reach.add(field.related_model._meta.concrete_model)
                        changed = True
        self.assertEqual(sorted(m._meta.label for m in reach), sorted(ROUTED_ROOTS))
        for label in ROUTED_ROOTS:
            model = apps.get_model(label)
            with self.subTest(model=label):
                for manager in (model._default_manager, model._base_manager):
                    self.assertIsInstance(manager.all(), TeamStateDeletionQuerySet)
                self.assertIsNot(model.delete, models.Model.delete)


class OwnedTournamentCacheTests(TransactionTestCase):
    def setUp(self) -> None:
        if not cacheops_settings.CACHEOPS_ENABLED:
            self.skipTest("cacheops disabled")

    def test_cached_tournament_reads_cleanly_after_its_organization_is_deleted(
        self,
    ) -> None:
        owner = Organization.objects.create(name="Cached owner")
        pk = Tournament.objects.create(
            name="Cached", date_played=timezone.now(), organization=owner
        ).pk
        self.assertEqual(Tournament.objects.get(pk=pk).organization_id, owner.pk)
        owner.delete()
        tournament = Tournament.objects.get(pk=pk)
        self.assertIsNone(tournament.organization_id)
        self.assertIsNone(tournament.organization)


def _plain_collect(objs: list[models.Model]) -> object:
    collector = Collector(using="default", origin=objs[0])
    collector.collect(objs)
    return collector.delete()
