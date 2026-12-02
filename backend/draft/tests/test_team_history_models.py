"""Draft history runs and checkpoints are append-only and self-validating."""

import uuid

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import RequestFactory, TestCase

from app.models import CustomUser
from draft.models import DraftCheckpoint, DraftHistoryRun
from draft.tests.team_fixtures import TimedDraftFixture
from tournament.models import TeamState
from tournament.models.immutable import ImmutableHistoryError


class DraftHistoryStorageTests(TestCase):
    def setUp(self) -> None:
        self.fx = TimedDraftFixture(prefix="hm", timer_enabled=False)
        self.run = DraftHistoryRun.objects.get(draft_identity_id=self.fx.draft.pk)
        self.checkpoint = DraftCheckpoint.objects.get(run=self.run)

    def test_initialized_checkpoint_is_first_of_its_run(self) -> None:
        self.assertEqual(self.checkpoint.sequence, 1)
        self.assertEqual(self.checkpoint.kind, "initialized")
        self.assertEqual(self.run.origin, "new_run")
        self.assertEqual(self.run.tournament_id, self.fx.tournament.pk)

    def test_orm_writes_are_rejected(self) -> None:
        for row in (self.run, self.checkpoint):
            with self.subTest(model=type(row).__name__):
                with self.assertRaises(ImmutableHistoryError):
                    row.save()
                with self.assertRaises(ImmutableHistoryError):
                    row.delete()
                manager = type(row).objects
                with self.assertRaises(ImmutableHistoryError):
                    manager.filter(pk=row.pk).update(recorded_at=row.recorded_at)
                with self.assertRaises(ImmutableHistoryError):
                    manager.filter(pk=row.pk).delete()
                with self.assertRaises(ImmutableHistoryError):
                    manager.bulk_update([row], ["recorded_at"])

    def test_raw_sql_writes_are_rejected(self) -> None:
        for table in ("draft_drafthistoryrun", "draft_draftcheckpoint"):
            for sql in (
                f"UPDATE {table} SET recorded_at = recorded_at",
                f"DELETE FROM {table}",
            ):
                with self.subTest(sql=sql):
                    with transaction.atomic(), self.assertRaises(IntegrityError):
                        with connection.cursor() as cursor:
                            cursor.execute(sql)

    def test_sequence_is_unique_per_run(self) -> None:
        with transaction.atomic(), self.assertRaises(IntegrityError):
            DraftCheckpoint.objects.bulk_create(
                [
                    DraftCheckpoint(
                        run=self.run,
                        sequence=1,
                        kind="initialized",
                        context=self.checkpoint.context,
                    )
                ]
            )

    def test_unknown_or_mismatched_state_ids_are_rejected(self) -> None:
        context = dict(self.checkpoint.context)
        team_id, state_id = next(iter(context["team_states"].items()))
        other = TeamState.objects.exclude(team_identity_id=int(team_id)).first()
        for states in (
            {team_id: str(uuid.uuid4())},
            {team_id: str(other.pk)},
            {team_id: "not-a-uuid"},
        ):
            with self.subTest(states=states):
                with self.assertRaises(ValidationError):
                    DraftCheckpoint.objects.create(
                        run=self.run,
                        sequence=9,
                        kind="initialized",
                        context={**context, "team_states": states},
                    )

    def test_malformed_context_is_rejected(self) -> None:
        for broken in (
            {**self.checkpoint.context, "schema_version": 2},
            {**self.checkpoint.context, "extra": True},
            {**self.checkpoint.context, "rounds": [{"round_id": 1}]},
            {
                **self.checkpoint.context,
                "rounds": list(reversed(self.checkpoint.context["rounds"])),
            },
        ):
            with self.subTest(broken=sorted(broken)):
                with self.assertRaises(ValidationError):
                    DraftCheckpoint.objects.create(
                        run=self.run, sequence=9, kind="initialized", context=broken
                    )

    def test_admin_is_read_only(self) -> None:
        superuser = CustomUser.objects.create_superuser(username="hm_admin")
        request = RequestFactory().get("/")
        request.user = superuser
        for model, row in (
            (DraftHistoryRun, self.run),
            (DraftCheckpoint, self.checkpoint),
        ):
            model_admin = admin.site._registry[model]
            with self.subTest(model=model.__name__):
                self.assertFalse(model_admin.has_add_permission(request))
                self.assertFalse(model_admin.has_change_permission(request, row))
                self.assertFalse(model_admin.has_delete_permission(request, row))
