from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, models, transaction
from django.test import RequestFactory, TestCase, override_settings

from tests.immutable_history import IMMUTABLE_TRIGGERS
from tournament.models import Game, GameLineupRevision
from tournament.models.game_lineup import LineupKind, LineupStatus
from tournament.models.immutable import ImmutableHistoryError
from tournament.services.game_lifecycle import LineupError
from tournament.services.game_lineup import lock_game_lineup
from tournament.tests.game_lineup_fixtures import LineupFixture, latest_state


@override_settings(CACHEOPS_ENABLED=False)
class GameLineupRevisionModelTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("glm")
        self.game = self.fx.game()
        self.revision = lock_game_lineup(
            self.game.pk, expected_version=0, actor_id=self.fx.staff.pk
        )

    def test_revision_rejects_orm_mutation(self) -> None:
        with self.assertRaises(ImmutableHistoryError):
            self.revision.save()
        with self.assertRaises(ImmutableHistoryError):
            self.revision.delete()
        rows = GameLineupRevision.objects.filter(pk=self.revision.pk)
        with self.assertRaises(ImmutableHistoryError):
            rows.update(reason="rewritten")
        with self.assertRaises(ImmutableHistoryError):
            rows.delete()

    def test_revision_rejects_raw_sql_mutation(self) -> None:
        for sql in (
            "UPDATE tournament_gamelineuprevision SET reason = 'x'",
            "DELETE FROM tournament_gamelineuprevision",
        ):
            with self.subTest(sql=sql), self.assertRaises(IntegrityError):
                with transaction.atomic(), connection.cursor() as cursor:
                    cursor.execute(sql)
        self.assertTrue(GameLineupRevision.objects.filter(pk=self.revision.pk).exists())

    def test_revision_requires_matching_two_sided_states(self) -> None:
        radiant = latest_state(self.fx.teams[0].pk)
        third = latest_state(self.fx.teams[2].pk)
        base = {
            "game_identity_id": self.game.pk,
            "tournament_id": self.fx.tournament.pk,
            "league_id": self.fx.league.pk,
            "organization_id": self.fx.org.pk,
            "version": 1,
            "kind": LineupKind.EXPLICIT_LOCK,
            "radiant_state": radiant,
            "radiant_team_identity_id": self.fx.teams[0].pk,
        }
        mismatched = GameLineupRevision(
            **base, dire_state=third, dire_team_identity_id=self.fx.teams[1].pk
        )
        with self.assertRaises(ValidationError):
            mismatched.clean()
        same_team = GameLineupRevision(
            **base, dire_state=radiant, dire_team_identity_id=self.fx.teams[0].pk
        )
        with self.assertRaises(ValidationError):
            same_team.clean()

    def test_correction_requires_actor_and_reason(self) -> None:
        revision = GameLineupRevision(
            game_identity_id=self.game.pk,
            tournament_id=self.fx.tournament.pk,
            league_id=self.fx.league.pk,
            organization_id=self.fx.org.pk,
            version=2,
            previous=self.revision,
            kind=LineupKind.CORRECTION,
            radiant_state=self.revision.radiant_state,
            dire_state=self.revision.dire_state,
            radiant_team_identity_id=self.revision.radiant_team_identity_id,
            dire_team_identity_id=self.revision.dire_team_identity_id,
        )
        with self.assertRaises(ValidationError):
            revision.clean()

    def test_version_is_unique_per_game(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            GameLineupRevision.objects.bulk_create(
                [
                    GameLineupRevision(
                        game_identity_id=self.game.pk,
                        tournament_id=self.fx.tournament.pk,
                        league_id=self.fx.league.pk,
                        organization_id=self.fx.org.pk,
                        version=1,
                        kind=LineupKind.EXPLICIT_LOCK,
                        radiant_state=self.revision.radiant_state,
                        dire_state=self.revision.dire_state,
                        radiant_team_identity_id=self.revision.radiant_team_identity_id,
                        dire_team_identity_id=self.revision.dire_team_identity_id,
                    )
                ]
            )

    def test_admin_is_read_only(self) -> None:
        model_admin = admin.site._registry[GameLineupRevision]
        request = RequestFactory().get("/")
        request.user = self.fx.staff
        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_change_permission(request, self.revision))
        self.assertFalse(model_admin.has_delete_permission(request, self.revision))

    def test_runner_teardown_registers_lineup_triggers(self) -> None:
        self.assertEqual(
            IMMUTABLE_TRIGGERS["tournament_gamelineuprevision"],
            ("gamelineuprevision_no_update", "gamelineuprevision_no_delete"),
        )


@override_settings(CACHEOPS_ENABLED=False)
class GameLiveTeamDeletionTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("gld")

    def test_live_team_fks_set_null(self) -> None:
        for name in ("radiant_team", "dire_team", "winning_team"):
            self.assertEqual(
                Game._meta.get_field(name).remote_field.on_delete, models.SET_NULL
            )

    def test_team_deletion_keeps_pinned_game_and_scalar_sides(self) -> None:
        game = self.fx.game()
        game.winning_team = self.fx.teams[0]
        game.status = "completed"
        game.save()
        revision = Game.objects.get(pk=game.pk).active_lineup
        self.assertIsNotNone(revision)
        loser, winner = self.fx.teams[1], self.fx.teams[0]
        winner_id = winner.pk
        winner.delete()
        game = Game.objects.get(pk=game.pk)
        self.assertIsNone(game.radiant_team_id)
        self.assertIsNone(game.winning_team_id)
        self.assertEqual(game.radiant_team_identity_id, winner_id)
        self.assertEqual(game.winning_team_identity_id, winner_id)
        self.assertEqual(game.dire_team_id, loser.pk)
        self.assertEqual(game.active_lineup_id, revision.pk)
        game.gameid = 123
        game.save()
        game.refresh_from_db()
        self.assertEqual(game.winning_team_identity_id, winner_id)


@override_settings(CACHEOPS_ENABLED=False)
class GameQuerySetGuardTests(TestCase):
    def setUp(self) -> None:
        self.fx = LineupFixture("glq")
        self.game = self.fx.game()

    def test_lifecycle_fields_cannot_be_bulk_written(self) -> None:
        rows = Game.objects.filter(pk=self.game.pk)
        with self.assertRaises(LineupError):
            rows.update(lineup_version=5)
        with self.assertRaises(LineupError):
            rows.update(historical_lineup_status=LineupStatus.LOCKED)
        self.game.status = "live"
        with self.assertRaises(LineupError):
            Game.objects.bulk_update([self.game], ["status"])
        with self.assertRaises(LineupError):
            Game.objects.bulk_create(
                [Game(tournament=self.fx.tournament, status="completed")]
            )

    def test_tracked_queryset_update_is_routed_through_lifecycle(self) -> None:
        Game.objects.filter(pk=self.game.pk).update(status="live")
        game = Game.objects.get(pk=self.game.pk)
        self.assertEqual(game.status, "live")
        self.assertIsNotNone(game.active_lineup_id)
        self.assertEqual(game.active_lineup.kind, LineupKind.AUTOMATIC_START)

    def test_untracked_update_stays_direct(self) -> None:
        Game.objects.filter(pk=self.game.pk).update(gameid=77)
        self.assertEqual(Game.objects.get(pk=self.game.pk).gameid, 77)

    def test_side_clear_outside_deletion_routes_through_save(self) -> None:
        Game.objects.filter(pk=self.game.pk).update(dire_team=None)
        game = Game.objects.get(pk=self.game.pk)
        self.assertIsNone(game.dire_team_id)
        self.assertIsNone(game.dire_team_identity_id)

    def test_team_deletion_detach_keeps_identity(self) -> None:
        dire_pk = self.fx.teams[1].pk
        self.fx.teams[1].delete()
        game = Game.objects.get(pk=self.game.pk)
        self.assertIsNone(game.dire_team_id)
        self.assertEqual(game.dire_team_identity_id, dire_pk)
