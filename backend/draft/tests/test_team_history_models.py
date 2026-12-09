"""Draft history runs and checkpoints are append-only and self-validating."""

import uuid
from typing import Any

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import RequestFactory, TestCase

from app.models import CustomUser
from draft.models import DraftCheckpoint, DraftHistoryRun
from draft.models.history import _CONTEXT_KEYS_V1
from draft.tests.legacy_checkpoints import insert_v1_checkpoint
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
            {**self.checkpoint.context, "schema_version": 3},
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

    def v1_context(self) -> dict[str, Any]:
        return {
            **{key: self.checkpoint.context[key] for key in _CONTEXT_KEYS_V1},
            "schema_version": 1,
        }

    def pool(
        self,
        players: list[dict[str, Any]],
        *,
        basis: str = "at_checkpoint",
        organization_id: int | None = 1,
    ) -> dict[str, Any]:
        return {
            "basis": basis,
            "rating_context": {
                "organization_id": organization_id,
                "league_id": None,
                "game_type": 1,
            },
            "players": players,
        }

    def create(
        self, pool: object, *, kind: str = "initialized", **fields: Any
    ) -> DraftCheckpoint:
        return DraftCheckpoint.objects.create(
            run=self.run,
            sequence=9,
            kind=kind,
            context={**self.checkpoint.context, "available_pool": pool},
            **fields,
        )

    def test_v2_context_is_accepted(self) -> None:
        self.assertEqual(self.checkpoint.schema_version, 2)
        self.assertEqual(
            set(self.checkpoint.context), _CONTEXT_KEYS_V1 | {"available_pool"}
        )
        created = self.create(
            self.pool([{"user_id": 1, "draft_mmr": 10}, {"user_id": 2, "draft_mmr": 0}])
        )
        self.assertEqual(created.schema_version, 2)
        self.assertEqual(created.available_pool["players"][0]["draft_mmr"], 10)

    def test_pick_with_choice_in_before_pick_pool_is_accepted(self) -> None:
        row = DraftCheckpoint.objects.create(
            run=self.run,
            sequence=9,
            kind="pick_committed",
            choice_id=5,
            context={
                **self.checkpoint.context,
                "available_pool": self.pool(
                    [{"user_id": 5, "draft_mmr": 0}], basis="before_pick"
                ),
            },
        )
        self.assertEqual(row.available_pool["basis"], "before_pick")

    def test_v1_context_is_rejected_on_create(self) -> None:
        with self.assertRaises(ValidationError):
            DraftCheckpoint.objects.create(
                run=self.run, sequence=9, kind="initialized", context=self.v1_context()
            )

    def test_negative_draft_mmr_is_accepted(self) -> None:
        row = self.create(self.pool([{"user_id": 3, "draft_mmr": -40}]))
        self.assertEqual(
            row.available_pool["players"], [{"user_id": 3, "draft_mmr": -40}]
        )

    def test_malformed_pool_is_rejected(self) -> None:
        one = [{"user_id": 1, "draft_mmr": 0}]
        cases: dict[str, tuple[object, dict[str, Any]]] = {
            "not a dict": ([], {}),
            "unsorted ids": (
                self.pool(
                    [{"user_id": 2, "draft_mmr": 0}, {"user_id": 1, "draft_mmr": 0}]
                ),
                {},
            ),
            "duplicate id": (
                self.pool(
                    [{"user_id": 1, "draft_mmr": 0}, {"user_id": 1, "draft_mmr": 0}]
                ),
                {},
            ),
            "string rating": (self.pool([{"user_id": 1, "draft_mmr": "3"}]), {}),
            "float rating": (self.pool([{"user_id": 1, "draft_mmr": 1.5}]), {}),
            "bool id": (self.pool([{"user_id": True, "draft_mmr": 0}]), {}),
            "extra player key": (
                self.pool([{"user_id": 1, "draft_mmr": 0, "name": "x"}]),
                {},
            ),
            "extra pool key": ({**self.pool(one), "size": 1}, {}),
            "bad rating context": (
                {**self.pool(one), "rating_context": {"organization_id": 1}},
                {},
            ),
            "unknown basis": (self.pool(one, basis="after_pick"), {}),
            "before_pick on roster_rebuilt": (
                self.pool(one, basis="before_pick"),
                {"kind": "roster_rebuilt"},
            ),
            "at_checkpoint on pick_committed": (
                self.pool(one),
                {"kind": "pick_committed", "choice_id": 1},
            ),
            "choice missing from before_pick": (
                self.pool(one, basis="before_pick"),
                {"kind": "pick_committed", "choice_id": 7},
            ),
            "rating without organization": (
                self.pool([{"user_id": 1, "draft_mmr": 5}], organization_id=None),
                {},
            ),
        }
        for name, (pool, fields) in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(ValidationError):
                    self.create(pool, **fields)

    def test_legacy_helper_writes_a_readable_v1_row(self) -> None:
        row = insert_v1_checkpoint(
            run=self.run, sequence=9, kind="initialized", context=self.v1_context()
        )
        self.assertEqual(row.schema_version, 1)
        self.assertIsNone(row.available_pool)
        self.assertEqual(row.team_state_ids(), self.checkpoint.team_state_ids())
        with transaction.atomic(), self.assertRaises(IntegrityError):
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE draft_draftcheckpoint SET kind = 'pick_skipped' WHERE id = %s",
                    [row.pk.hex],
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
