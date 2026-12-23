"""Draft sockets carry bounded current-run history metadata only."""

from unittest.mock import patch

from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.db import transaction
from django.test import TransactionTestCase, override_settings
from django.urls import re_path

from draft.consumers.team import DraftConsumer
from draft.models import CheckpointKind, Draft, DraftCheckpoint, DraftRound
from draft.services.team_history import capture_draft_checkpoint
from draft.services.team_state import build_draft_state
from draft.services.team_timeout import skip_turn
from draft.tests.team_fixtures import TimedDraftFixture, dumps
from draft.tests.ws_helpers import read_until_type

FORBIDDEN_KEYS: set[str] = {
    "reason",
    "actor_id",
    "details",
    "via",
    "team_states",
    "available_pool",
}


class GroupRecordingLayer:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []

    async def group_send(self, group: str, message: dict) -> None:
        self.sent.append((group, message))


def keys_of(value: object) -> set[str]:
    if isinstance(value, dict):
        found = set(value)
        for item in value.values():
            found |= keys_of(item)
        return found
    if isinstance(value, list):
        return set().union(*(keys_of(item) for item in value)) if value else set()
    return set()


def run_checkpoints(draft_id: int) -> list[DraftCheckpoint]:
    run_id = Draft.objects.nocache().get(pk=draft_id).active_run_id
    return list(DraftCheckpoint.objects.filter(run_id=run_id).order_by("sequence"))


@override_settings(CACHEOPS_ENABLED=False)
class HistoryBroadcastTests(TransactionTestCase):
    def setUp(self) -> None:
        self.fx = TimedDraftFixture(timer_enabled=False, prefix="hws")
        self.layer = GroupRecordingLayer()
        patcher = patch(
            "draft.services.team_broadcast.get_channel_layer", return_value=self.layer
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def states(self, draft_pk: int | None = None) -> list[dict]:
        group = f"draft_{draft_pk if draft_pk is not None else self.fx.draft.pk}"
        return [
            m["draft_state"]
            for g, m in self.layer.sent
            if g == group and "draft_state" in m
        ]

    def assert_tournament_slim(self, tournament_pk: int, draft_pk: int) -> None:
        sent = [m for g, m in self.layer.sent if g == f"tournament_{tournament_pk}"]
        self.assertTrue(sent)
        for message in sent:
            self.assertEqual(set(message), {"type", "payload", "draft_state"})
            self.assertEqual(message["type"], "draft.event")
            self.assertEqual(message["draft_state"], {"pk": draft_pk})

    def test_pick_broadcast_keeps_envelope_and_adds_committed_ids(self) -> None:
        rnd = self.fx.round(1)
        response = self.fx.pick(rnd, self.fx.staff, self.fx.players[0])
        self.assertEqual(response.status_code, 201, response.data)
        picked = run_checkpoints(self.fx.draft.pk)[-1]

        groups = {group for group, _ in self.layer.sent}
        self.assertEqual(
            groups, {f"draft_{self.fx.draft.pk}", f"tournament_{self.fx.tournament.pk}"}
        )
        for group, message in self.layer.sent:
            if group != f"draft_{self.fx.draft.pk}":
                continue
            self.assertEqual(set(message), {"type", "payload", "draft_state"})
            self.assertEqual(message["type"], "draft.event")
            self.assertIn("_users", message["draft_state"])
        self.assert_tournament_slim(self.fx.tournament.pk, self.fx.draft.pk)
        state = self.states()[0]
        self.assertEqual(
            state["history"],
            {"active_run_id": str(picked.run_id), "latest_sequence": picked.sequence},
        )
        first = next(r for r in state["draft_rounds"] if r["pk"] == rnd.pk)
        self.assertEqual(first["committed_checkpoint_id"], str(picked.pk))
        self.assertEqual(first["history_availability"], "captured")
        self.assertFalse(keys_of(state) & FORBIDDEN_KEYS)
        self.assertIsNotNone(picked.available_pool)
        for _, message in self.layer.sent:
            self.assertFalse(keys_of(message) & FORBIDDEN_KEYS)

    def test_undo_broadcast_advances_sequence_and_clears_pointer(self) -> None:
        rnd = self.fx.round(1)
        self.fx.pick(rnd, self.fx.staff, self.fx.players[0])
        self.layer.sent.clear()
        response = self.fx.undo(self.fx.staff)
        self.assertEqual(response.status_code, 200, response.data)
        undone = run_checkpoints(self.fx.draft.pk)[-1]
        self.assertEqual(undone.kind, "pick_undone")
        state = self.states()[-1]
        self.assertEqual(state["history"]["latest_sequence"], undone.sequence)
        first = next(r for r in state["draft_rounds"] if r["pk"] == rnd.pk)
        self.assertIsNone(first["committed_checkpoint_id"])
        self.assertEqual(first["history_availability"], "not_picked")
        self.assertIsNotNone(undone.available_pool)
        for _, message in self.layer.sent:
            self.assertFalse(keys_of(message) & FORBIDDEN_KEYS)
        self.assert_tournament_slim(self.fx.tournament.pk, self.fx.draft.pk)

    def test_timeout_skip_broadcast_reports_new_sequence(self) -> None:
        timed = TimedDraftFixture(prefix="hwsskip")
        timed.start()
        self.layer.sent.clear()
        draft = Draft.objects.nocache().get(pk=timed.draft.pk)
        active = draft.active_round
        with transaction.atomic():
            skip_turn(draft, DraftRound.objects.nocache().get(pk=active.pk))
        skipped = run_checkpoints(timed.draft.pk)[-1]
        self.assertEqual(skipped.kind, "pick_skipped")
        self.assertTrue(self.states(timed.draft.pk))
        self.assertEqual(
            self.states(timed.draft.pk)[-1]["history"]["latest_sequence"],
            skipped.sequence,
        )
        for _, message in self.layer.sent:
            self.assertFalse(keys_of(message) & FORBIDDEN_KEYS)
        self.assert_tournament_slim(timed.tournament.pk, timed.draft.pk)

    def test_rolled_back_pick_sends_nothing(self) -> None:
        before = len(run_checkpoints(self.fx.draft.pk))
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                self.fx.pick(self.fx.round(1), self.fx.staff, self.fx.players[0])
                raise RuntimeError("rollback")
        self.assertEqual(self.layer.sent, [])
        self.assertEqual(len(run_checkpoints(self.fx.draft.pk)), before)

    def test_state_size_does_not_grow_with_retained_checkpoints(self) -> None:
        def without_sequence() -> str:
            state = build_draft_state(self.fx.draft.pk, fresh=True)
            state["history"] = {**state["history"], "latest_sequence": None}
            return dumps(state)

        baseline = without_sequence()
        draft = Draft.objects.nocache().get(pk=self.fx.draft.pk)
        for _ in range(20):
            capture_draft_checkpoint(draft, kind=CheckpointKind.ROSTER_REBUILT)
        self.assertEqual(without_sequence(), baseline)
        self.assertEqual(
            build_draft_state(self.fx.draft.pk, fresh=True)["history"][
                "latest_sequence"
            ],
            21,
        )


@override_settings(CACHEOPS_ENABLED=False)
class HistoryReconnectTests(TransactionTestCase):
    def setUp(self) -> None:
        self.fx = TimedDraftFixture(timer_enabled=False, prefix="hwsc")

    def application(self) -> URLRouter:
        return URLRouter(
            [re_path(r"api/draft/(?P<draft_id>\d+)/$", DraftConsumer.as_asgi())]
        )

    async def initial_state(self) -> dict:
        communicator = WebsocketCommunicator(
            self.application(), f"/api/draft/{self.fx.draft.pk}/"
        )
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        frame = await read_until_type(communicator, "initial_state")
        await communicator.disconnect()
        return frame

    async def test_reconnect_reports_authoritative_history_metadata(self) -> None:
        def pick() -> DraftCheckpoint:
            self.fx.pick(self.fx.round(1), self.fx.staff, self.fx.players[0])
            return run_checkpoints(self.fx.draft.pk)[-1]

        first = await self.initial_state()
        self.assertEqual(
            set(first), {"type", "draft_state", "captain_fresh", "server_time"}
        )
        self.assertEqual(first["draft_state"]["history"]["latest_sequence"], 1)
        picked = await database_sync_to_async(pick)()
        frame = await self.initial_state()
        self.assertEqual(
            frame["draft_state"]["history"],
            {"active_run_id": str(picked.run_id), "latest_sequence": picked.sequence},
        )
        rounds = {r["pick_number"]: r for r in frame["draft_state"]["draft_rounds"]}
        self.assertEqual(rounds[1]["committed_checkpoint_id"], str(picked.pk))
        self.assertIsNotNone(picked.available_pool)
        self.assertFalse(keys_of(frame) & FORBIDDEN_KEYS)
