import json
from unittest.mock import patch

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.test.client import RequestFactory

from tournament.checks import immutable_history_database
from tournament.models import Team, TeamLog, TeamState
from tournament.models.immutable import ImmutableHistoryError
from tournament.services.team_state_payload import capture_team_payloads


class TeamStateModelTests(TestCase):
    def setUp(self) -> None:
        self.team = Team.objects.create(name="Original")
        self.payload = capture_team_payloads([self.team], using="default")[self.team.pk]
        self.state = TeamState.objects.get(team_identity_id=self.team.pk, revision=1)
        self.assertEqual(self.state.payload, self.payload)

    def test_unique_revision_and_protected_ledger_references(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            TeamState.objects.create(
                team_identity_id=self.team.pk,
                revision=1,
                origin="creation",
                payload=self.payload,
            )
        log = TeamLog.objects.create(
            team=self.team,
            before_state=self.state,
            after_state=self.state,
            action="creation",
            via="system",
        )
        self.assertEqual(log.after_state_id, self.state.pk)

    def test_all_orm_mutations_are_rejected(self) -> None:
        for operation in (
            lambda: self.state.save(),
            lambda: self.state.delete(),
            lambda: TeamState.objects.filter(pk=self.state.pk).update(revision=2),
            lambda: TeamState.objects.bulk_update([self.state], ["revision"]),
            lambda: TeamState.objects.all().delete(),
            lambda: TeamState._base_manager.filter(pk=self.state.pk).update(revision=2),
        ):
            with (
                self.subTest(operation=operation),
                self.assertRaises(ImmutableHistoryError),
            ):
                operation()

    def test_raw_sql_update_and_delete_are_rejected(self) -> None:
        for sql in (
            "UPDATE tournament_teamstate SET revision = 2",
            "DELETE FROM tournament_teamstate",
        ):
            with (
                self.subTest(sql=sql),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                with connection.cursor() as cursor:
                    cursor.execute(sql)

    def test_bulk_insert_validates_payload_and_disallows_conflict_replacement(
        self,
    ) -> None:
        valid = TeamState(
            team_identity_id=999, revision=1, origin="creation", payload=self.payload
        )
        TeamState.objects.bulk_create([valid])
        self.assertEqual(TeamState.objects.get(pk=valid.pk).payload, self.payload)
        for options in ({"ignore_conflicts": True}, {"update_conflicts": True}):
            with self.assertRaises(ImmutableHistoryError):
                TeamState.objects.bulk_create([valid], **options)
        invalid = TeamState(
            team_identity_id=998,
            revision=1,
            origin="creation",
            payload={**self.payload, "email": "private"},
        )
        with self.assertRaises(ValidationError):
            TeamState.objects.bulk_create([invalid])

    def test_team_deletion_preserves_exact_payload(self) -> None:
        TeamLog.objects.create(
            team=self.team, after_state=self.state, action="creation", via="system"
        )
        before = json.dumps(self.state.payload, sort_keys=True)
        self.team.delete()
        self.state.refresh_from_db()
        self.assertEqual(json.dumps(self.state.payload, sort_keys=True), before)

    def test_payload_validation_rejects_private_or_noncanonical_data(self) -> None:
        for payload in (
            {**self.payload, "email": "private"},
            {**self.payload, "member_ids": [2, 1, 1]},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                TeamState.objects.create(
                    team_identity_id=999, revision=1, origin="creation", payload=payload
                )

    def test_rating_context_organization_must_match_scope(self) -> None:
        def state(
            org_id: int | None, league_id: int | None, rated: int | None
        ) -> TeamState:
            context = {**self.payload["rating_context"]}
            context.update(organization_id=rated, league_id=league_id)
            return TeamState(
                team_identity_id=997,
                revision=1,
                origin="creation",
                organization_id=org_id,
                league_id=league_id,
                payload={**self.payload, "rating_context": context},
            )

        for valid in (state(5, None, 5), state(5, None, None), state(5, 3, 5)):
            with self.subTest(scope=valid.scope):
                valid.clean()
        for invalid in (state(5, 3, None), state(5, None, 6), state(None, None, 5)):
            with self.subTest(scope=invalid.scope), self.assertRaises(ValidationError):
                invalid.clean()

    def test_read_only_admin(self) -> None:
        model_admin = admin.site._registry[TeamState]
        request = RequestFactory().get("/")
        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_change_permission(request, self.state))
        self.assertFalse(model_admin.has_delete_permission(request, self.state))

    def test_deployment_rejects_unsupported_vendor(self) -> None:
        self.assertEqual(immutable_history_database(None, databases=["default"]), [])
        with patch.object(connection, "vendor", "postgresql"):
            errors = immutable_history_database(None, databases=["default"])
        self.assertEqual([error.id for error in errors], ["tournament.E001"])
