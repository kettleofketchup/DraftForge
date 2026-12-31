"""Tests for Team Draft WebSocket consumer (DraftConsumer)."""

import json
from datetime import date
from typing import Any
from unittest.mock import AsyncMock, patch

from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.backends.utils import CursorWrapper
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import re_path

from draft.consumers.team import DraftConsumer
from draft.models import Draft, DraftEvent, DraftRound
from draft.tests.ws_helpers import (
    assert_no_frame_except_ping,
    next_non_ping_output,
    read_until_type,
)
from tournament.models import Team, Tournament

User = get_user_model()


class DraftConsumerFixtures(TransactionTestCase):
    def setUp(self):
        """Set up test fixtures."""
        self.captain1 = User.objects.create_user(
            username="draft_captain1",
            password="testpass123",
        )
        self.captain2 = User.objects.create_user(
            username="draft_captain2",
            password="testpass123",
        )
        self.spectator = User.objects.create_user(
            username="draft_spectator",
            password="testpass123",
        )
        self.player1 = User.objects.create_user(
            username="draft_player1",
            password="testpass123",
        )

        # Create tournament with draft
        self.tournament = Tournament.objects.create(
            name="Draft Consumer Test Tournament",
            date_played=date.today(),
        )
        self.tournament.users.add(
            self.captain1, self.captain2, self.player1, self.spectator
        )

        self.team1 = Team.objects.create(
            tournament=self.tournament,
            name="Draft Test Team 1",
            captain=self.captain1,
            draft_order=1,
        )
        self.team2 = Team.objects.create(
            tournament=self.tournament,
            name="Draft Test Team 2",
            captain=self.captain2,
            draft_order=2,
        )

        self.draft = Draft.objects.create(
            tournament=self.tournament,
            draft_style="snake",
        )

    def get_application(self):
        """Get the test ASGI application."""
        return URLRouter(
            [
                re_path(
                    r"api/draft/(?P<draft_id>\d+)/$",
                    DraftConsumer.as_asgi(),
                ),
            ]
        )

    async def connect_to_draft(self, draft_id=None, user=None):
        """Connect and return (communicator, initial_state, initial_events)."""
        if draft_id is None:
            draft_id = self.draft.pk
        communicator = WebsocketCommunicator(
            self.get_application(),
            f"/api/draft/{draft_id}/",
        )
        if user:
            communicator.scope["user"] = user
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        initial_state = await read_until_type(communicator, "initial_state")
        initial_events = await read_until_type(communicator, "initial_events")
        if user is not None and user.pk == self.captain1.pk:
            await read_until_type(communicator, "draft_event")
        return communicator, initial_state, initial_events


class DraftConsumerTestCase(DraftConsumerFixtures):
    """Test cases for DraftConsumer WebSocket consumer."""

    # =========================================================================
    # Connection Tests
    # =========================================================================

    async def test_initial_events_frame_has_no_draft_state(self):
        communicator, initial_state, initial_events = await self.connect_to_draft(
            user=self.spectator
        )
        self.assertEqual(initial_state["type"], "initial_state")
        self.assertNotIn("draft_state", initial_events)
        await communicator.disconnect()

    async def test_connect_valid_draft(self):
        """WebSocket connects and receives initial_state then initial_events."""
        communicator, initial_state, initial_events = await self.connect_to_draft(
            user=self.spectator
        )
        self.assertEqual(initial_state["draft_state"]["pk"], self.draft.pk)
        self.assertIn("events", initial_events)
        await communicator.disconnect()

    async def test_pings_arrive_after_initial_frames(self):
        communicator, _, _ = await self.connect_to_draft(user=self.spectator)
        frame = await read_until_type(communicator, "ping", timeout=2.5)
        self.assertEqual(frame["type"], "ping")
        await communicator.disconnect()

    async def test_connect_invalid_draft(self):
        """Rejects connection for non-existent draft IDs."""
        communicator = WebsocketCommunicator(
            self.get_application(),
            "/api/draft/99999/",
        )
        communicator.scope["user"] = self.spectator

        connected, close_code = await communicator.connect()
        self.assertFalse(connected)

    async def test_connect_without_user(self):
        """Connection works without authenticated user (spectator mode)."""
        communicator = WebsocketCommunicator(
            self.get_application(),
            f"/api/draft/{self.draft.pk}/",
        )
        # No user set in scope

        connected, _ = await communicator.connect()
        self.assertTrue(connected)

        initial_state = await read_until_type(communicator, "initial_state")
        initial_events = await read_until_type(communicator, "initial_events")
        self.assertEqual(initial_state["type"], "initial_state")
        self.assertEqual(initial_events["type"], "initial_events")

        await communicator.disconnect()

    # =========================================================================
    # Initial Events Tests
    # =========================================================================

    async def test_initial_state_contains_draft_state(self):
        """draft_state in initial_state has tournament and draft info."""
        communicator, initial_state, _ = await self.connect_to_draft(
            user=self.spectator
        )

        draft_state = initial_state["draft_state"]
        self.assertIsNotNone(draft_state)
        self.assertEqual(draft_state["pk"], self.draft.pk)

        await communicator.disconnect()

    async def test_initial_events_include_existing_events(self):
        """initial_events contains previously created draft events."""

        @database_sync_to_async
        def create_events():
            DraftEvent.objects.create(
                draft=self.draft,
                event_type="draft_started",
                payload={"captain_count": 2},
            )
            DraftEvent.objects.create(
                draft=self.draft,
                event_type="captain_assigned",
                payload={
                    "captain_name": "draft_captain1",
                    "team_name": "Draft Test Team 1",
                },
            )

        await create_events()

        communicator, _, initial_events = await self.connect_to_draft(
            user=self.spectator
        )

        events = initial_events["events"]
        self.assertEqual(len(events), 2)

        await communicator.disconnect()

    async def test_draft_state_has_users_dict(self):
        """_users dict present in draft_state for frontend cache hydration."""
        communicator, initial_state, _ = await self.connect_to_draft(
            user=self.spectator
        )

        draft_state = initial_state["draft_state"]
        self.assertIn("_users", draft_state)
        self.assertIsInstance(draft_state["_users"], dict)

        await communicator.disconnect()

    async def test_draft_state_has_draft_rounds(self):
        """draft_state includes draft_rounds array."""

        @database_sync_to_async
        def create_round():
            DraftRound.objects.create(
                draft=self.draft,
                captain=self.captain1,
                pick_number=1,
            )

        await create_round()

        communicator, initial_state, _ = await self.connect_to_draft(
            user=self.spectator
        )

        draft_state = initial_state["draft_state"]
        self.assertIn("draft_rounds", draft_state)
        self.assertEqual(len(draft_state["draft_rounds"]), 1)

        await communicator.disconnect()

    # =========================================================================
    # Event Forwarding Tests
    # =========================================================================

    async def test_draft_event_forwarded(self):
        """Channel layer draft.event message reaches connected client."""
        communicator, _, _ = await self.connect_to_draft(user=self.spectator)

        channel_layer = get_channel_layer()
        await channel_layer.group_send(
            f"draft_{self.draft.pk}",
            {
                "type": "draft.event",
                "payload": {
                    "event_type": "player_picked",
                    "captain_name": "draft_captain1",
                    "picked_name": "draft_player1",
                    "pick_number": 1,
                },
            },
        )

        response = await read_until_type(communicator, "draft_event")
        self.assertEqual(response["event"]["event_type"], "player_picked")
        self.assertEqual(response["event"]["captain_name"], "draft_captain1")
        self.assertEqual(response["event"]["picked_name"], "draft_player1")

        await communicator.disconnect()

    async def test_draft_state_in_forwarded_event(self):
        """Forwarded events include updated draft_state when present."""
        communicator, _, _ = await self.connect_to_draft(user=self.spectator)

        channel_layer = get_channel_layer()
        mock_state = {"id": self.draft.pk, "draft_style": "snake"}
        await channel_layer.group_send(
            f"draft_{self.draft.pk}",
            {
                "type": "draft.event",
                "payload": {"event_type": "player_picked"},
                "draft_state": mock_state,
            },
        )

        response = await read_until_type(communicator, "draft_event")
        self.assertIn("draft_state", response)
        self.assertEqual(response["draft_state"]["id"], self.draft.pk)

        await communicator.disconnect()

    async def test_event_without_draft_state(self):
        """Events without draft_state don't include that field."""
        communicator, _, _ = await self.connect_to_draft(user=self.spectator)

        channel_layer = get_channel_layer()
        await channel_layer.group_send(
            f"draft_{self.draft.pk}",
            {
                "type": "draft.event",
                "payload": {"event_type": "draft_started"},
                # No draft_state field
            },
        )

        response = await read_until_type(communicator, "draft_event")
        self.assertNotIn("draft_state", response)

        await communicator.disconnect()

    # =========================================================================
    # Disconnect Tests
    # =========================================================================

    async def test_disconnect_clean(self):
        """No errors on clean disconnect."""
        communicator, _, _ = await self.connect_to_draft(user=self.spectator)
        await communicator.disconnect()
        # No exception = pass

    async def test_force_disconnect(self):
        """force_disconnect closes with 4012: daphne only sends 1000 or 3000-4999."""
        communicator, _, _ = await self.connect_to_draft(user=self.spectator)

        channel_layer = get_channel_layer()
        await channel_layer.group_send(
            f"draft_{self.draft.pk}",
            {"type": "force.disconnect"},
        )

        # Connection should close
        response = await next_non_ping_output(communicator, timeout=5)
        self.assertEqual(response["type"], "websocket.close")
        self.assertEqual(response.get("code", 1000), 4012)

    async def test_read_only_ignores_incoming_messages(self):
        """Consumer ignores incoming messages (read-only WS)."""
        communicator, _, _ = await self.connect_to_draft(user=self.spectator)

        # Send a message — should be silently ignored
        await communicator.send_json_to({"type": "some_action", "data": "test"})

        await assert_no_frame_except_ping(communicator, 0.5)

        await communicator.disconnect()

    # =========================================================================
    # Multiple Clients Tests
    # =========================================================================

    async def test_multiple_spectators_receive_events(self):
        """Multiple connected clients all receive the same broadcast events."""
        comm1, _, _ = await self.connect_to_draft(user=self.spectator)
        comm2, _, _ = await self.connect_to_draft(user=self.captain1)
        await read_until_type(comm1, "draft_event")

        channel_layer = get_channel_layer()
        await channel_layer.group_send(
            f"draft_{self.draft.pk}",
            {
                "type": "draft.event",
                "payload": {"event_type": "draft_started"},
            },
        )

        response1 = await read_until_type(comm1, "draft_event")
        response2 = await read_until_type(comm2, "draft_event")

        self.assertEqual(response1["type"], "draft_event")
        self.assertEqual(response2["type"], "draft_event")
        self.assertEqual(
            response1["event"]["event_type"],
            response2["event"]["event_type"],
        )

        await comm1.disconnect()
        await comm2.disconnect()


class DraftConsumerUsersOmissionTests(DraftConsumerFixtures):
    async def say_hello(self, comm: WebsocketCommunicator) -> None:
        # Only valid while _users_request_answered is False (after connect or a relayed state).
        await comm.send_json_to({"type": "hello", "features": ["omit_unchanged_users"]})
        await comm.send_json_to({"type": "users_request"})
        await read_until_type(comm, "users_map")

    async def send_state(self, v: str, users: dict[str, dict]) -> None:
        await get_channel_layer().group_send(
            f"draft_{self.draft.pk}",
            {
                "type": "draft.event",
                "payload": {"event_type": "player_picked"},
                "draft_state": {"pk": self.draft.pk, "_users_v": v, "_users": users},
            },
        )

    @staticmethod
    def users_of(initial_state: dict[str, Any]) -> tuple[str, dict[str, dict]]:
        state = initial_state["draft_state"]
        return state["_users_v"], state["_users"]

    async def test_without_hello_users_always_forwarded(self) -> None:
        comm, initial_state, _ = await self.connect_to_draft(user=self.spectator)
        v, users = self.users_of(initial_state)
        for _ in range(2):
            await self.send_state(v, users)
            frame = await read_until_type(comm, "draft_event")
            self.assertEqual(frame["draft_state"]["_users"], users)
        await comm.disconnect()

    async def test_hello_omits_unchanged_users(self) -> None:
        comm, initial_state, _ = await self.connect_to_draft(user=self.spectator)
        v, users = self.users_of(initial_state)
        await self.say_hello(comm)
        await self.send_state(v, users)
        frame = await read_until_type(comm, "draft_event")
        self.assertNotIn("_users", frame["draft_state"])
        self.assertEqual(frame["draft_state"]["_users_v"], v)
        await comm.disconnect()

    async def test_changed_version_forwards_then_omits(self) -> None:
        comm, initial_state, _ = await self.connect_to_draft(user=self.spectator)
        _, users = self.users_of(initial_state)
        await self.say_hello(comm)
        new_v = "ffffffffffffffff"
        await self.send_state(new_v, users)
        frame = await read_until_type(comm, "draft_event")
        self.assertEqual(frame["draft_state"]["_users"], users)
        await self.send_state(new_v, users)
        frame = await read_until_type(comm, "draft_event")
        self.assertNotIn("_users", frame["draft_state"])
        self.assertEqual(frame["draft_state"]["_users_v"], new_v)
        await comm.disconnect()

    async def test_users_request_reply_and_extra_request(self) -> None:
        comm, initial_state, _ = await self.connect_to_draft(user=self.spectator)
        v, users = self.users_of(initial_state)
        await comm.send_json_to({"type": "hello", "features": ["omit_unchanged_users"]})

        real_execute = CursorWrapper.execute
        with (
            patch("draft.consumers.team.build_draft_state") as build,
            patch.object(
                CursorWrapper, "execute", autospec=True, side_effect=real_execute
            ) as execute,
        ):
            ctx = CaptureQueriesContext(connection)
            await database_sync_to_async(ctx.__enter__)()
            await comm.send_json_to({"type": "users_request"})
            reply = await read_until_type(comm, "users_map")
            await database_sync_to_async(ctx.__exit__)(None, None, None)
        self.assertEqual(reply, {"type": "users_map", "_users_v": v, "_users": users})
        build.assert_not_called()
        execute.assert_not_called()
        self.assertEqual(len(ctx.captured_queries), 0)

        await comm.send_json_to({"type": "users_request"})
        await assert_no_frame_except_ping(comm, 0.5)

        await self.send_state(v, users)
        frame = await read_until_type(comm, "draft_event")
        self.assertEqual(frame["draft_state"]["_users"], users)

        await self.send_state(v, users)
        frame = await read_until_type(comm, "draft_event")
        self.assertNotIn("_users", frame["draft_state"])
        await comm.disconnect()

    async def test_two_consumers_one_hello(self) -> None:
        comm_a, initial_state, _ = await self.connect_to_draft(user=self.spectator)
        comm_b, _, _ = await self.connect_to_draft(user=self.player1)
        v, users = self.users_of(initial_state)
        await self.say_hello(comm_a)
        await self.send_state(v, users)
        frame_a = await read_until_type(comm_a, "draft_event")
        frame_b = await read_until_type(comm_b, "draft_event")
        self.assertNotIn("_users", frame_a["draft_state"])
        self.assertEqual(frame_b["draft_state"]["_users"], users)
        await comm_a.disconnect()
        await comm_b.disconnect()

    async def test_non_captain_heartbeat_still_ignored(self) -> None:
        with patch.object(
            DraftConsumer, "handle_heartbeat", new_callable=AsyncMock
        ) as heartbeat:
            comm, _, _ = await self.connect_to_draft(user=self.spectator)
            await comm.send_json_to({"type": "heartbeat"})
            await assert_no_frame_except_ping(comm, 0.5)
            heartbeat.assert_not_awaited()
            await comm.disconnect()

    async def test_malformed_hello_is_ignored(self) -> None:
        comm, initial_state, _ = await self.connect_to_draft(user=self.spectator)
        v, users = self.users_of(initial_state)
        await comm.send_json_to([1, 2])
        await comm.send_json_to({"type": "hello", "features": "omit_unchanged_users"})
        await comm.send_json_to({"type": "hello"})
        await assert_no_frame_except_ping(comm, 0.5)
        await self.send_state(v, users)
        frame = await read_until_type(comm, "draft_event")
        self.assertEqual(frame["draft_state"]["_users"], users)
        await comm.disconnect()

    async def test_draft_event_does_not_mutate_group_message(self) -> None:
        v = "0123456789abcdef"
        users = {"1": {"pk": 1, "username": "a"}}
        event = {
            "type": "draft.event",
            "payload": {"event_type": "player_picked"},
            "draft_state": {"pk": self.draft.pk, "_users_v": v, "_users": users},
        }

        def make() -> DraftConsumer:
            consumer = DraftConsumer()
            consumer.draft_id = self.draft.pk
            consumer.channel_name = "test.channel"
            consumer._tick_wanted = False
            consumer.send = AsyncMock()
            return consumer

        a = make()
        a._omit_unchanged_users = True
        a._sent_users_v = v
        b = make()

        await a.draft_event(event)
        await b.draft_event(event)

        self.assertIn("_users", event["draft_state"])
        sent_a = json.loads(a.send.await_args.kwargs["text_data"])
        sent_b = json.loads(b.send.await_args.kwargs["text_data"])
        self.assertNotIn("_users", sent_a["draft_state"])
        self.assertEqual(sent_b["draft_state"]["_users"], users)
