from io import StringIO
from typing import Any
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from events.tests.actors import SYSTEM
from league.models import League, LeagueUser
from org.models import Organization, OrgUser
from org.views import ClaimRequestViewSet
from tests.populate.utils import ensure_org_user
from tournament.management.commands import sync_prod_tournaments
from tournament.models import Game, Team, TeamLog, TeamState, Tournament
from tournament.models.team_log import TeamLogAction
from tournament.serializers.tournament import (
    _is_pre_draft_team,
    delete_pre_draft_captain_teams,
)
from tournament.services.bracket_placement import apply_bracket_placements
from tournament.services.team_state_recording import team_state_change
from tournament.tests.test_prod_tournament_commands import (
    TOURNAMENT_GET,
    TOURNAMENTS_GET,
    tournament_payload,
)
from user.discord_accounts import merge_discord_accounts
from user.models import PositionsModel
from user.tests.test_prod_import_commands import fake_response


def states(team_id: int) -> list[TeamState]:
    return list(TeamState.objects.filter(team_identity_id=team_id).order_by("revision"))


class WritePathFixture(TestCase):
    def setUp(self) -> None:
        self.staff = CustomUser.objects.create_superuser(
            username="paths_staff", password="x"
        )
        self.client = APIClient()
        self.client.force_authenticate(self.staff)
        self.tournament = Tournament.objects.create(
            name="Paths Cup", date_played=timezone.now()
        )
        self.a = CustomUser.objects.create_user(username="paths_a")
        self.b = CustomUser.objects.create_user(username="paths_b")
        self.c = CustomUser.objects.create_user(username="paths_c")
        self.tournament.users.add(self.a, self.b, self.c)
        with team_state_change([]):
            self.team = Team.objects.create(
                tournament=self.tournament, name="Paths", captain=self.a
            )
            self.team.members.add(self.a, self.b)
        self.log_marker = set(TeamLog.objects.values_list("pk", flat=True))

    def operation_logs(self, team_id: int | None = None) -> Any:
        rows = TeamLog.objects.exclude(pk__in=self.log_marker).order_by("pk")
        if team_id is not None:
            rows = rows.filter(team_snapshot_id=team_id)
        return rows


class SerializerWritePathTests(WritePathFixture):
    def test_patch_records_one_state_bound_to_legacy_patch(self) -> None:
        before = states(self.team.pk)[-1]

        response = self.client.patch(
            f"/api/teams/{self.team.pk}/",
            {"name": "Patched", "member_ids": [self.a.pk, self.c.pk]},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(states(self.team.pk)), before.revision + 1)
        [row] = self.operation_logs(self.team.pk)
        self.assertEqual(row.action, TeamLogAction.LEGACY_PATCH)
        self.assertEqual(row.before_state_id, before.pk)
        self.assertEqual(row.after_state.payload["name"], "Patched")
        self.assertEqual(row.after_state.payload["member_ids"], [self.a.pk, self.c.pk])
        self.assertEqual(
            TeamState.objects.get(pk=before.pk).payload["member_ids"],
            [self.a.pk, self.b.pk],
        )

    def test_serializer_create_with_members_is_one_creation_state(self) -> None:
        response = self.client.post(
            "/api/teams/",
            {
                "name": "Created",
                "tournament_id": self.tournament.pk,
                "captain_id": self.c.pk,
                "member_ids": [self.b.pk, self.c.pk],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        team = Team.objects.get(name="Created")
        [state] = states(team.pk)
        self.assertEqual(state.origin, "creation")
        self.assertEqual(state.payload["member_ids"], [self.b.pk, self.c.pk])
        self.assertEqual(state.payload["captain_id"], self.c.pk)
        [row] = TeamLog.objects.filter(team_snapshot_id=team.pk)
        self.assertEqual(row.action, TeamLogAction.CREATION)
        self.assertEqual(row.after_state_id, state.pk)

    def test_patch_emptying_team_deletes_it_with_before_only_log(self) -> None:
        before = states(self.team.pk)[-1]
        team_pk = self.team.pk

        response = self.client.patch(
            f"/api/teams/{team_pk}/", {"member_ids": []}, format="json"
        )

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Team.objects.filter(pk=team_pk).exists())
        [row] = self.operation_logs(team_pk)
        self.assertEqual(row.action, TeamLogAction.LEGACY_PATCH)
        self.assertEqual(row.before_state_id, before.pk)
        self.assertIsNone(row.after_state_id)
        self.assertEqual(states(team_pk), [before])


class DeletionWritePathTests(WritePathFixture):
    def test_view_delete_binds_before_only_team_deleted_log(self) -> None:
        before = states(self.team.pk)[-1]
        team_pk = self.team.pk

        response = self.client.delete(f"/api/teams/{team_pk}/")

        self.assertEqual(response.status_code, 204)
        [row] = self.operation_logs(team_pk)
        self.assertEqual(row.action, TeamLogAction.TEAM_DELETED)
        self.assertEqual(row.before_state_id, before.pk)
        self.assertIsNone(row.after_state_id)
        self.assertEqual(states(team_pk), [before])

    def test_queryset_delete_writes_before_only_team_deleted_log(self) -> None:
        before = states(self.team.pk)[-1]
        team_pk = self.team.pk

        Team.objects.filter(pk=team_pk).delete()

        [row] = self.operation_logs(team_pk)
        self.assertEqual(row.action, TeamLogAction.TEAM_DELETED)
        self.assertEqual(row.before_state_id, before.pk)
        self.assertIsNone(row.after_state_id)
        self.assertIsNone(row.team_id)
        self.assertEqual(row.details["before"]["member_ids"], [self.a.pk, self.b.pk])
        self.assertEqual(states(team_pk), [before])

    def test_tournament_delete_logs_each_deleted_team_once(self) -> None:
        other = Team.objects.create(tournament=self.tournament, name="Other")
        latest = {pk: states(pk)[-1] for pk in (self.team.pk, other.pk)}
        self.log_marker = set(TeamLog.objects.values_list("pk", flat=True))

        self.tournament.delete()

        for pk, state in latest.items():
            [row] = self.operation_logs(pk)
            self.assertEqual(row.action, TeamLogAction.TEAM_DELETED)
            self.assertEqual(row.before_state_id, state.pk)
            self.assertIsNone(row.after_state_id)
            self.assertEqual(states(pk), [state])

    def test_pre_draft_captain_team_pruning_is_audited(self) -> None:
        with team_state_change([]):
            solo = Team.objects.create(
                tournament=self.tournament, name="Solo", captain=self.c
            )
            solo.members.add(self.c)
        before = states(solo.pk)[-1]
        self.log_marker = set(TeamLog.objects.values_list("pk", flat=True))

        delete_pre_draft_captain_teams(self.tournament, {self.c.pk})

        self.assertFalse(Team.objects.filter(pk=solo.pk).exists())
        [row] = self.operation_logs(solo.pk)
        self.assertEqual(row.action, TeamLogAction.TEAM_DELETED)
        self.assertEqual(row.before_state_id, before.pk)
        self.assertIsNone(row.after_state_id)
        self.assertNotEqual(row.reason, "")


class RatingDriftPruningTests(TestCase):
    def setUp(self) -> None:
        self.staff = CustomUser.objects.create_superuser(
            username="drift_staff", password="x"
        )
        self.client = APIClient()
        self.client.force_authenticate(self.staff)
        org = Organization.objects.create(name="Drift Org")
        self.tournament = Tournament.objects.create(
            name="Drift Cup",
            date_played=timezone.now(),
            league=League.objects.create(name="Drift League", organization=org),
        )
        self.captain = CustomUser.objects.create_user(username="drift_captain")
        self.other = CustomUser.objects.create_user(username="drift_other")
        self.late = CustomUser.objects.create_user(username="drift_late")
        ensure_org_user(self.captain, org, mmr=3000)
        self.tournament.users.add(self.captain, self.other)
        with team_state_change([]):
            self.team = Team.objects.create(
                tournament=self.tournament, name="Drift", captain=self.captain
            )
            self.team.members.add(self.captain)
        ensure_org_user(self.captain, org, mmr=4200)
        self.tournament.users.add(self.late)
        self.assertIn(
            TeamLogAction.CAPTURE_REFRESH,
            TeamLog.objects.filter(team=self.team).values_list("action", flat=True),
        )
        self.before = states(self.team.pk)[-1]

    def test_rating_capture_keeps_team_pre_draft(self) -> None:
        self.assertTrue(_is_pre_draft_team(self.team))

        delete_pre_draft_captain_teams(self.tournament, {self.captain.pk})

        self.assert_pruned()

    def assert_pruned(self) -> None:
        team_id = self.team.pk
        self.assertFalse(Team.objects.filter(pk=team_id).exists())
        row = TeamLog.objects.filter(team_snapshot_id=team_id).latest("pk")
        self.assertEqual(row.action, TeamLogAction.TEAM_DELETED)
        self.assertEqual(row.before_state_id, self.before.pk)
        self.assertIsNone(row.after_state_id)

    def test_member_removal_prunes_team_after_rating_capture(self) -> None:
        response = self.client.delete(
            f"/api/tournaments/{self.tournament.pk}/members/{self.captain.pk}/"
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assert_pruned()

    def test_tournament_update_prunes_team_after_rating_capture(self) -> None:
        response = self.client.patch(
            f"/api/tournaments/{self.tournament.pk}/",
            {"user_ids": [self.other.pk, self.late.pk]},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assert_pruned()


class PlacementWritePathTests(WritePathFixture):
    def test_manual_placement_binds_set_placement_log(self) -> None:
        before = states(self.team.pk)[-1]

        response = self.client.patch(
            f"/api/bracket/tournaments/{self.tournament.pk}/teams/{self.team.pk}/placement/",
            {"placement": 3, "reason": "manual"},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        [row] = self.operation_logs(self.team.pk)
        self.assertEqual(row.action, TeamLogAction.SET_PLACEMENT)
        self.assertEqual(row.before_state_id, before.pk)
        self.assertEqual(row.after_state.payload["placement"], 3)

    def test_derived_placements_record_each_changed_team(self) -> None:
        other = Team.objects.create(tournament=self.tournament, name="Loser")
        Game.objects.create(
            tournament=self.tournament,
            round=1,
            radiant_team=self.team,
            dire_team=other,
            winning_team=self.team,
            status="completed",
        )
        self.log_marker = set(TeamLog.objects.values_list("pk", flat=True))

        changed = apply_bracket_placements(self.tournament.pk, {})

        for pk, placement in changed.items():
            [row] = self.operation_logs(pk)
            self.assertEqual(row.after_state.payload["placement"], placement)


class ImportWritePathTests(WritePathFixture):
    def test_csv_import_labels_new_and_existing_team_observations(self) -> None:
        newcomer = CustomUser.objects.create_user(
            username="csv_new",
            positions=PositionsModel.objects.create(),
            steamid=76561198099999901,
        )
        joiner = CustomUser.objects.create_user(
            username="csv_join",
            positions=PositionsModel.objects.create(),
            steamid=76561198099999902,
        )

        response = self.client.post(
            f"/api/tournaments/{self.tournament.pk}/import-csv/",
            {
                "rows": [
                    {
                        "steam_friend_id": str(newcomer.steamid),
                        "team_name": "Imported",
                        "team_captain": True,
                    },
                    {"steam_friend_id": str(joiner.steamid), "team_name": "Paths"},
                ]
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        imported = Team.objects.get(name="Imported")
        [state] = states(imported.pk)
        self.assertEqual(state.origin, "creation")
        self.assertEqual(state.payload["member_ids"], [newcomer.pk])
        self.assertEqual(state.payload["captain_id"], newcomer.pk)
        [created] = self.operation_logs(imported.pk)
        self.assertEqual(created.action, TeamLogAction.CREATION)
        self.assertEqual(created.actor_id, self.staff.pk)
        self.assertIn("CSV", created.reason)
        [changed] = self.operation_logs(self.team.pk)
        self.assertEqual(changed.action, TeamLogAction.STATE_CHANGE)
        self.assertIn("CSV", changed.reason)
        self.assertIn(joiner.pk, changed.after_state.payload["member_ids"])

    def test_prod_import_records_one_labelled_creation_per_team(self) -> None:
        with patch(TOURNAMENT_GET, return_value=fake_response(tournament_payload())):
            call_command("import_prod_tournament", "77", stdout=StringIO())

        tournament = Tournament.objects.get(name="Real-Spring Cup")
        for team in tournament.teams.all():
            [state] = states(team.pk)
            self.assertEqual(state.origin, "creation")
            self.assertEqual(
                state.payload["member_ids"],
                sorted(team.members.values_list("pk", flat=True)),
            )
            [row] = TeamLog.objects.filter(team_snapshot_id=team.pk)
            self.assertEqual(row.action, TeamLogAction.CREATION)
            self.assertIn("production", row.reason)

    def test_prod_sync_deletes_existing_teams_with_before_only_logs(self) -> None:
        before = states(self.team.pk)[-1]
        detail = tournament_payload()
        base = sync_prod_tournaments.PROD_API_URL
        responses = {
            sync_prod_tournaments.PROD_LIST_URL: [{"pk": 77, "name": "Spring Cup"}],
            f"{base}77/": detail,
        }

        def get(url: str, **kwargs: Any) -> MagicMock:
            return fake_response(responses[url])

        with patch(TOURNAMENTS_GET, side_effect=get):
            call_command("sync_prod_tournaments", stdout=StringIO())

        self.assertFalse(Team.objects.filter(pk=self.team.pk).exists())
        [row] = self.operation_logs(self.team.pk)
        self.assertEqual(row.action, TeamLogAction.TEAM_DELETED)
        self.assertEqual(row.before_state_id, before.pk)
        self.assertIsNone(row.after_state_id)
        self.assertEqual(states(self.team.pk), [before])
        for team in Team.objects.all():
            self.assertEqual([s.origin for s in states(team.pk)], ["creation"])


class MergeWritePathTests(WritePathFixture):
    def test_claim_merge_records_one_revision_with_new_live_ids(self) -> None:
        claimer = CustomUser.objects.create_user(
            username="paths_claimer", positions=PositionsModel.objects.create()
        )
        before = states(self.team.pk)[-1]
        target_pk = self.a.pk

        ClaimRequestViewSet()._merge_profiles(claimer, self.a, actor=SYSTEM)

        after = states(self.team.pk)
        self.assertEqual(len(after), before.revision + 1)
        self.assertEqual(after[-1].payload["captain_id"], claimer.pk)
        self.assertEqual(
            after[-1].payload["member_ids"], sorted([claimer.pk, self.b.pk])
        )
        frozen = TeamState.objects.get(pk=before.pk)
        self.assertEqual(frozen.payload["captain_id"], target_pk)
        self.assertEqual(frozen.payload["member_ids"], [target_pk, self.b.pk])

    def test_discord_merge_records_one_revision_with_new_live_ids(self) -> None:
        keep = CustomUser.objects.create_user(username="paths_keep")
        drop = CustomUser.objects.create_user(username="paths_drop")
        self.team.members.add(drop)
        before = states(self.team.pk)[-1]
        drop_pk = drop.pk

        merge_discord_accounts(keep=keep, drop=drop)

        after = states(self.team.pk)
        self.assertEqual(len(after), before.revision + 1)
        self.assertEqual(
            after[-1].payload["member_ids"], sorted([self.a.pk, self.b.pk, keep.pk])
        )
        self.assertEqual(
            TeamState.objects.get(pk=before.pk).payload["member_ids"],
            sorted([self.a.pk, self.b.pk, drop_pk]),
        )

    def test_league_user_merge_moves_team_to_kept_membership(self) -> None:
        org = Organization.objects.create(name="Paths Org")
        league = League.objects.create(name="Paths League", organization=org)
        keep = CustomUser.objects.create_user(username="paths_lu_keep")
        keep_ou = OrgUser.objects.create(user=keep, organization=org)
        drop_ou = OrgUser.objects.create(user=self.c, organization=org)
        existing = LeagueUser.objects.create(
            user=keep, org_user=keep_ou, league=league, mmr=3000
        )
        loser = LeagueUser.objects.create(
            user=self.c, org_user=drop_ou, league=league, mmr=4000
        )
        self.team.league_users.add(loser)
        before = states(self.team.pk)[-1]

        merge_discord_accounts(keep=keep, drop=self.c)

        after = states(self.team.pk)
        self.assertEqual(len(after), before.revision + 1)
        self.assertEqual(after[-1].payload["league_user_ids"], [existing.pk])
        self.assertEqual(
            TeamState.objects.get(pk=before.pk).payload["league_user_ids"],
            [loser.pk],
        )
