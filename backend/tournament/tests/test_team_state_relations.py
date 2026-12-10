from unittest import mock

from asgiref.sync import async_to_sync
from django.db import DatabaseError, connection
from django.db.models.signals import m2m_changed
from django.test import TestCase
from django.urls import reverse as url_reverse
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from league.models import League, LeagueUser
from org.models import Organization, OrgUser
from tournament.models import Game, Team, TeamLog, TeamState, Tournament
from tournament.serializers.tournament import _is_pre_draft_team
from tournament.services.team_state_recording import (
    TeamStateChange,
    team_state_change,
)


class TeamStateRelationTests(TestCase):
    def setUp(self) -> None:
        self.org = Organization.objects.create(name="Relations")
        self.league = League.objects.create(name="Relations", organization=self.org)
        self.tournament = Tournament.objects.create(
            name="Relations", date_played=timezone.now(), league=self.league
        )
        self.captain = CustomUser.objects.create_user(username="relation_captain")
        self.player = CustomUser.objects.create_user(username="relation_player")
        self.team = Team.objects.create(
            name="Relations", tournament=self.tournament, captain=self.captain
        )
        self.team.members.add(self.captain, self.player)
        self.lu = LeagueUser.objects.create(
            league=self.league,
            user=self.player,
            org_user=OrgUser.objects.create(organization=self.org, user=self.player),
        )
        self.other = Team.objects.create(name="Other", tournament=self.tournament)
        Game.objects.create(
            tournament=self.tournament, radiant_team=self.team, dire_team=self.other
        )

    def state_count(self) -> int:
        return TeamState.objects.filter(team_identity_id=self.team.pk).count()

    def test_four_relations_forward_reverse_operation_matrix(self) -> None:
        for field, payload_key, reverse_name in (
            ("members", "member_ids", "teams_as_member"),
            ("dropin_members", "dropin_ids", "teams_as_dropin"),
            ("left_members", "left_ids", "teams_as_left"),
            ("league_users", "league_user_ids", "teams"),
        ):
            obj = self.lu if field == "league_users" else self.player
            for reverse in (False, True):
                manager = (
                    getattr(obj, reverse_name) if reverse else getattr(self.team, field)
                )
                target = self.team if reverse else obj
                for operation in ("add", "remove", "set", "clear"):
                    with self.subTest(
                        field=field, reverse=reverse, operation=operation
                    ):
                        manager.remove(target)
                        before = self.state_count()
                        if operation in ("add", "set"):
                            if operation == "add":
                                manager.add(target)
                            else:
                                manager.set([target], clear=True)
                            expected = True
                        else:
                            manager.add(target)
                            before = self.state_count()
                            if operation == "clear":
                                manager.clear()
                            else:
                                manager.remove(target)
                            expected = False
                        self.assertEqual(self.state_count(), before + 1)
                        state = TeamState.objects.filter(
                            team_identity_id=self.team.pk
                        ).latest("revision")
                        self.assertEqual(obj.pk in state.payload[payload_key], expected)

    def test_members_clear_add_preserves_final_leadership_and_team(self) -> None:
        team = Team.objects.create(name="No references", captain=self.captain)
        team.members.add(self.captain)
        before = TeamState.objects.filter(team_identity_id=team.pk).count()
        team.members.set([self.captain, self.player], clear=True)
        team.refresh_from_db()
        self.assertEqual(team.captain_id, self.captain.pk)
        self.assertEqual(
            TeamState.objects.filter(team_identity_id=team.pk).count(), before + 1
        )

    def test_stale_instance_does_not_overwrite_current_leadership(self) -> None:
        fresh = Team.objects.get(pk=self.team.pk)
        fresh.captain = self.player
        fresh.save(update_fields=["captain"])
        self.team.members.remove(self.captain)
        fresh.refresh_from_db()
        self.assertEqual(fresh.captain_id, self.player.pk)
        rows = TeamLog.objects.filter(team=self.team, action="system_succession")
        self.assertFalse(rows.exists())

    def test_async_related_manager_methods_record_one_operation_each(self) -> None:
        before = self.state_count()
        async_to_sync(self.team.dropin_members.aadd)(self.player)
        self.assertEqual(self.state_count(), before + 1)
        async_to_sync(self.team.dropin_members.aset)([self.captain], clear=True)
        self.assertEqual(self.state_count(), before + 2)
        async_to_sync(self.team.dropin_members.aremove)(self.captain)
        self.assertEqual(self.state_count(), before + 3)
        async_to_sync(self.team.dropin_members.aclear)()
        self.assertEqual(self.state_count(), before + 3)

    def test_ordinary_removal_without_succession_records(self) -> None:
        before = self.state_count()
        self.team.members.remove(self.player)
        self.assertEqual(self.state_count(), before + 1)
        self.assertEqual(
            TeamState.objects.filter(team_identity_id=self.team.pk)
            .latest("revision")
            .payload["member_ids"],
            [self.captain.pk],
        )

    def test_clear_consumes_before_clear_stashes(self) -> None:
        self.team.members.clear()
        self.assertNotIn("_members_before_clear", self.team.__dict__)
        self.assertNotIn("_chat_tenure_before_clear", self.team.__dict__)
        self.other.members.add(self.player)
        self.player.teams_as_member.clear()
        self.assertNotIn("_teams_before_clear", self.player.__dict__)
        self.assertNotIn("_chat_tenure_before_clear", self.player.__dict__)

    def test_reverse_add_and_remove_include_only_target_teams(self) -> None:
        unrelated = Team.objects.create(
            name="Elsewhere",
            tournament=Tournament.objects.create(
                name="Elsewhere", date_played=timezone.now()
            ),
        )
        unrelated.members.add(self.player)
        included: list[int] = []
        original = TeamStateChange.include

        def spy(frame: TeamStateChange, team_ids: list[int]) -> None:
            included.extend(team_ids)
            original(frame, team_ids)

        with mock.patch.object(TeamStateChange, "include", spy):
            self.player.teams_as_member.add(self.other)
            self.player.teams_as_member.remove(self.other)
            self.player.teams_as_member.set([self.team, unrelated, self.other])
        self.assertNotIn(unrelated.pk, included)
        self.assertNotIn(self.team.pk, included)
        self.assertIn(self.other.pk, included)

    def test_set_nested_clear_add_has_one_final_revision(self) -> None:
        before = self.state_count()
        self.team.dropin_members.set([self.player], clear=True)
        self.assertEqual(self.state_count(), before + 1)

    def test_reverse_tournament_removal_preserves_placed_roster(self) -> None:
        self.tournament.users.add(self.player)
        placed = Team.objects.create(
            name="Placed", tournament=self.tournament, placement=1
        )
        placed.members.add(self.player)
        self.player.tournaments.remove(self.tournament)
        self.assertFalse(self.team.members.filter(pk=self.player.pk).exists())
        self.assertTrue(placed.members.filter(pk=self.player.pk).exists())

    def test_owned_through_rows_do_not_block_pre_draft(self) -> None:
        team = Team.objects.create(
            name="Captain only", tournament=self.tournament, captain=self.player
        )
        team.members.add(self.player)
        self.assertTrue(_is_pre_draft_team(team))

    def _exception_matrix(
        self,
        *,
        sql: bool,
        field: str = "dropin_members",
        reverse_name: str = "teams_as_dropin",
        user: CustomUser | None = None,
        directions: tuple[bool, ...] = (False, True),
    ) -> None:
        user = user or self.player
        through = getattr(Team, field).through
        table = through._meta.db_table
        for reverse in directions:
            for operation in ("add", "remove", "set", "clear"):
                manager = (
                    getattr(user, reverse_name)
                    if reverse
                    else getattr(self.team, field)
                )
                target = self.team if reverse else user
                manager.remove(target)
                if operation in ("remove", "clear"):
                    manager.add(target)
                    if user.pk == self.captain.pk:
                        team = Team.objects.get(pk=self.team.pk)
                        team.captain = self.captain
                        team.save()
                before = self.state_count()
                logs = TeamLog.objects.count()

                def invoke() -> None:
                    with team_state_change([self.team.pk]):
                        if operation == "set":
                            manager.set([target], clear=True)
                        elif operation == "clear":
                            manager.clear()
                        else:
                            getattr(manager, operation)(target)

                def fail_signal(sender: type, action: str, **kwargs: object) -> None:
                    if action.startswith("post_"):
                        raise RuntimeError("post failed")

                def fail_sql(
                    execute: object,
                    query: str,
                    params: object,
                    many: bool,
                    context: object,
                ) -> object:
                    if (
                        query.lstrip().upper().startswith(("INSERT", "DELETE"))
                        and table in query
                    ):
                        raise DatabaseError("sql failed")
                    return execute(query, params, many, context)

                with self.subTest(field=field, reverse=reverse, operation=operation):
                    with self.captureOnCommitCallbacks() as callbacks:
                        if sql:
                            with (
                                connection.execute_wrapper(fail_sql),
                                self.assertRaisesRegex(DatabaseError, "sql failed"),
                            ):
                                invoke()
                        else:
                            m2m_changed.connect(fail_signal, sender=through)
                            try:
                                with self.assertRaisesRegex(
                                    RuntimeError, "post failed"
                                ):
                                    invoke()
                            finally:
                                m2m_changed.disconnect(fail_signal, sender=through)
                    self.assertEqual(callbacks, [])
                    self.assertEqual(self.state_count(), before)
                    self.assertEqual(TeamLog.objects.count(), logs)
                    with self.captureOnCommitCallbacks() as callbacks:
                        invoke()
                    self.assertTrue(callbacks)
                    self.assertEqual(self.state_count(), before + 1)
                    with self.assertRaisesMessage(RuntimeError, "related manager"):
                        through.objects.create(team=self.team, customuser=self.captain)

    def test_relation_sql_failure_cleans_owner(self) -> None:
        self._exception_matrix(sql=True)
        self._exception_matrix(
            sql=True, field="members", reverse_name="teams_as_member"
        )

    def test_post_signal_exception_cleans_owner(self) -> None:
        self._exception_matrix(sql=False)
        self._exception_matrix(
            sql=False, field="members", reverse_name="teams_as_member"
        )

    def test_reverse_relation_exception_rollback_and_retry(self) -> None:
        for sql in (False, True):
            self._exception_matrix(
                sql=sql,
                field="members",
                reverse_name="teams_as_member",
                user=self.captain,
                directions=(True,),
            )

    def test_captain_removal_records_one_succession_and_state(self) -> None:
        before = self.state_count()
        logs = set(TeamLog.objects.values_list("pk", flat=True))
        self.team.members.remove(self.captain)
        self.team.refresh_from_db()
        self.assertEqual(self.team.captain_id, self.player.pk)
        self.assertEqual(self.state_count(), before + 1)
        new_logs = TeamLog.objects.exclude(pk__in=logs).filter(
            team_snapshot_id=self.team.pk
        )
        self.assertEqual(
            list(new_logs.values_list("action", flat=True)), ["system_succession"]
        )
        latest = TeamState.objects.filter(team_identity_id=self.team.pk).latest(
            "revision"
        )
        self.assertEqual(new_logs.get().after_state_id, latest.pk)

    def test_reverse_tournament_clear_removes_live_rosters(self) -> None:
        self.tournament.users.add(self.player)
        before = self.state_count()
        self.player.tournaments.clear()
        self.assertFalse(self.tournament.users.filter(pk=self.player.pk).exists())
        self.assertFalse(self.team.members.filter(pk=self.player.pk).exists())
        self.assertEqual(self.state_count(), before + 1)

    def _fill_all_rosters(self) -> None:
        self.team.dropin_members.add(self.player)
        self.team.left_members.add(self.captain)
        self.team.league_users.add(self.lu)

    def test_tournament_instance_delete_with_full_rosters(self) -> None:
        self._fill_all_rosters()
        team_ids = [self.team.pk, self.other.pk]
        self.tournament.delete()
        self.assertFalse(Team.objects.filter(pk__in=team_ids).exists())
        for field in ("members", "dropin_members", "left_members", "league_users"):
            through = getattr(Team, field).through
            self.assertFalse(
                through.objects.filter(team_id__in=team_ids).exists(), field
            )

    def test_tournament_api_delete_with_full_rosters(self) -> None:
        self._fill_all_rosters()
        staff = CustomUser.objects.create_user(username="relation_staff")
        staff.is_staff = True
        staff.is_superuser = True
        staff.save()
        client = APIClient()
        client.force_authenticate(staff)
        resp = client.delete(
            url_reverse("tournaments-detail", args=[self.tournament.pk])
        )
        self.assertEqual(resp.status_code, 204, resp.content)
        self.assertFalse(Tournament.objects.filter(pk=self.tournament.pk).exists())
        self.assertFalse(Team.objects.filter(pk=self.team.pk).exists())

    def test_user_without_roster_rows_can_be_deleted(self) -> None:
        loner = CustomUser.objects.create_user(username="relation_loner")
        self.tournament.users.add(loner)
        loner.delete()
        self.assertFalse(CustomUser.objects.filter(pk=loner.pk).exists())

    def test_rostered_user_delete_records_owned_revision(self) -> None:
        before = self.state_count()
        self.player.delete()
        self.assertEqual(self.state_count(), before + 1)
        latest = TeamState.objects.filter(team_identity_id=self.team.pk).latest(
            "revision"
        )
        self.assertNotIn(self.lu.user_id, latest.payload["member_ids"])
        self.assertNotIn(self.lu.pk, latest.payload["league_user_ids"])

    def test_owner_cascade_delete_is_supported(self) -> None:
        Team.objects.filter(pk=self.other.pk).delete()
        self.assertFalse(Team.objects.filter(pk=self.other.pk).exists())

    def test_direct_through_default_and_base_writes_rejected(self) -> None:
        through = Team.members.through
        for manager in (through._default_manager, through._base_manager):
            row = manager.get(team=self.team, customuser=self.player)
            operations = (
                lambda: manager.create(team=self.team, customuser=self.captain),
                lambda: manager.filter(pk=row.pk).delete(),
                lambda: manager.filter(pk=row.pk)._raw_delete("default"),
                lambda: manager.filter(pk=row.pk).update(customuser=self.captain),
                lambda: manager.bulk_create(
                    [through(team=self.team, customuser=self.captain)]
                ),
                lambda: manager.bulk_update([row], ["customuser"]),
                lambda: row.save(),
                lambda: row.delete(),
            )
            for operation in operations:
                with self.subTest(manager=manager.name, operation=operation):
                    with self.assertRaisesMessage(RuntimeError, "related manager"):
                        operation()
        self.assertTrue(self.team.members.filter(pk=self.player.pk).exists())


class OwnerResolutionTests(TestCase):
    def test_callable_team_ids_resolve_inside_owner_transaction(self) -> None:
        captain = CustomUser.objects.create_user(username="resolver_captain")
        team = Team.objects.create(name="Resolver", captain=captain)
        team.members.add(captain)
        seen: list[bool] = []

        def resolve() -> list[int]:
            seen.append(connection.in_atomic_block)
            return [team.pk]

        with team_state_change(resolve) as owner:
            self.assertIn(team.pk, owner.before)
        self.assertEqual(seen, [True])

    def test_emptied_team_tenure_sees_original_identity(self) -> None:
        captain = CustomUser.objects.create_user(username="tenure_captain")
        team = Team.objects.create(name="Tenure", captain=captain)
        team.members.add(captain)
        team_id = team.pk
        seen: list[tuple[str, int | None]] = []

        def tenure(
            sender: object, instance: Team, action: str, *args: object, **kwargs: object
        ) -> None:
            seen.append((action, instance.pk))

        with mock.patch("draft.signals.herodraft_chat_roster_tenure", tenure):
            team.members.remove(captain)

        self.assertFalse(Team.objects.filter(pk=team_id).exists())
        self.assertIn(("post_remove", team_id), seen)
        self.assertEqual({pk for _, pk in seen}, {team_id})
        self.assertIsNone(team.pk)
