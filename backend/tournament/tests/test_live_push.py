"""Tournament writes tell the tournament's open pages to refetch (issue #964)."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any
from unittest import mock

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.core.serializers.json import DjangoJSONEncoder
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import path
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.models import Draft, DraftEvent, DraftOptions, DraftRound, HeroDraft
from draft.serializers.team import (
    PRIVATE_EVENT_USER_FIELDS,
    PUBLIC_EVENT_ACTOR_FIELDS,
    PublicDraftEventSerializer,
)
from draft.services.hero import new_herodraft_for_game
from draft.services.shuffle import reassign_round_captain
from draft.services.team_broadcast import broadcast_event
from draft.services.team_state import recent_draft_events
from draft.views.team_picks import _record_picked_event
from league.models import League
from org.models import Organization
from steam.models import Match
from tournament import broadcast
from tournament.consumers import TournamentConsumer
from tournament.models import Game, Team, Tournament
from user.models import PositionsModel
from user.serializers import TournamentUserSerializer


class LivePushTest(TestCase):
    def setUp(self) -> None:
        self.admin = CustomUser.objects.create_superuser(
            username="push_admin", password="x", email="push@test.com"
        )
        self.org = Organization.objects.create(name="Push Org", owner=self.admin)
        self.league = League.objects.create(
            name="Push League", organization=self.org, steam_league_id=96401
        )
        self.tournament = Tournament.objects.create(
            name="Push Cup", date_played=timezone.now(), league=self.league
        )
        self.captains = [
            CustomUser.objects.create_user(username=f"push_cap{i}", password="x")
            for i in range(2)
        ]
        self.player = CustomUser.objects.create_user(username="push_p", password="x")
        self.tournament.users.add(*self.captains, self.player)
        self.teams = []
        for i, captain in enumerate(self.captains):
            team = Team.objects.create(
                tournament=self.tournament, name=f"Push {i}", captain=captain
            )
            team.members.add(captain)
            self.teams.append(team)
        self.game = Game.objects.create(
            tournament=self.tournament,
            radiant_team=self.teams[0],
            dire_team=self.teams[1],
            round=1,
            position=0,
            bracket_type="winners",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def sent(
        self, call: Callable[[], Response], *, ok: bool = True
    ) -> list[dict[str, Any]]:
        with mock.patch("tournament.broadcast.send") as send:
            with self.captureOnCommitCallbacks(execute=True):
                response = call()
        self.assertEqual(
            response.status_code < 300, ok, getattr(response, "data", None)
        )
        for args in send.call_args_list:
            self.assertEqual(args.args[0], self.tournament.pk)
        return [args.args[1] for args in send.call_args_list]

    def assert_bracket_update(
        self, messages: list[dict[str, Any]], game_id: int | None
    ) -> None:
        self.assertIn({"type": "bracket.update", "game_id": game_id}, messages)

    def assert_tournament_update(
        self, messages: list[dict[str, Any]], kind: str, team_id: int | None = None
    ) -> None:
        self.assertIn(
            {"type": "tournament.update", "kind": kind, "team_id": team_id}, messages
        )

    def test_save_bracket(self) -> None:
        match = {
            "id": "w-1-0",
            "round": 1,
            "position": 0,
            "bracketType": "winners",
            "eliminationType": "single",
            "radiantTeam": {"pk": self.teams[0].pk},
            "direTeam": {"pk": self.teams[1].pk},
            "status": "pending",
        }
        messages = self.sent(
            lambda: self.client.post(
                f"/api/bracket/tournaments/{self.tournament.pk}/save/",
                {"matches": [match]},
                format="json",
            )
        )
        self.assert_bracket_update(messages, None)

    def test_advance_winner(self) -> None:
        messages = self.sent(
            lambda: self.client.post(
                f"/api/bracket/games/{self.game.pk}/advance-winner/",
                {"winner": "radiant"},
                format="json",
            )
        )
        self.assert_bracket_update(messages, self.game.pk)

    def test_unset_winner(self) -> None:
        self.game.winning_team = self.teams[0]
        self.game.status = "completed"
        self.game.save()
        messages = self.sent(
            lambda: self.client.post(
                f"/api/bracket/games/{self.game.pk}/advance-winner/",
                {"winner": None},
                format="json",
            )
        )
        self.assert_bracket_update(messages, self.game.pk)

    def test_refused_write_sends_nothing(self) -> None:
        messages = self.sent(
            lambda: self.client.post(
                f"/api/bracket/games/{self.game.pk}/advance-winner/",
                {"winner": "bogus"},
                format="json",
            ),
            ok=False,
        )
        self.assertEqual(messages, [])

    def test_set_team_placement(self) -> None:
        team = self.teams[0]
        messages = self.sent(
            lambda: self.client.patch(
                f"/api/bracket/tournaments/{self.tournament.pk}/teams/{team.pk}/placement/",
                {"placement": 3},
                format="json",
            )
        )
        self.assert_tournament_update(messages, "placement", team.pk)

    def test_team_rename(self) -> None:
        team = self.teams[0]
        messages = self.sent(
            lambda: self.client.post(
                f"/api/teams/{team.pk}/rename/",
                {"name": "Renamed", "reason": "tidy"},
                format="json",
            )
        )
        self.assert_tournament_update(messages, "team", team.pk)

    def test_team_standin(self) -> None:
        team = self.teams[0]
        messages = self.sent(
            lambda: self.client.post(
                f"/api/teams/{team.pk}/standins/",
                {"user_id": self.player.pk, "reason": "late"},
                format="json",
            )
        )
        self.assert_tournament_update(messages, "team", team.pk)

    def test_team_legacy_patch(self) -> None:
        team = self.teams[0]
        messages = self.sent(
            lambda: self.client.patch(
                f"/api/teams/{team.pk}/",
                {"draft_order": 4},
                format="json",
            )
        )
        self.assert_tournament_update(messages, "team", team.pk)

    def test_team_legacy_patch_roster(self) -> None:
        team = self.teams[0]
        messages = self.sent(
            lambda: self.client.patch(
                f"/api/teams/{team.pk}/",
                {"member_ids": [self.captains[0].pk, self.player.pk]},
                format="json",
            )
        )
        self.assert_tournament_update(messages, "team", team.pk)

    def test_team_create(self) -> None:
        messages = self.sent(
            lambda: self.client.post(
                "/api/team/register",
                {"name": "Fresh", "tournament_id": self.tournament.pk},
                format="json",
            )
        )
        team = Team.objects.get(name="Fresh")
        self.assert_tournament_update(messages, "team", team.pk)

    def test_create_team_from_captain(self) -> None:
        messages = self.sent(
            lambda: self.client.post(
                "/api/tournaments/create-team-from-captain",
                {"tournament_pk": self.tournament.pk, "user_pk": self.player.pk},
                format="json",
            )
        )
        team = Team.objects.get(tournament=self.tournament, captain=self.player)
        self.assert_tournament_update(messages, "team", team.pk)

    def test_add_member(self) -> None:
        outsider = CustomUser.objects.create_user(username="push_out", password="x")
        messages = self.sent(
            lambda: self.client.post(
                f"/api/tournaments/{self.tournament.pk}/members/",
                {"user_id": outsider.pk},
                format="json",
            )
        )
        self.assert_tournament_update(messages, "members")

    def test_remove_player_via_tournament_patch(self) -> None:
        keep = [u.pk for u in self.captains]
        messages = self.sent(
            lambda: self.client.patch(
                f"/api/tournaments/{self.tournament.pk}/",
                {"user_ids": keep},
                format="json",
            )
        )
        self.assert_tournament_update(messages, "settings")

    def test_csv_import(self) -> None:
        CustomUser.objects.create_user(
            username="push_csv", password="x", steamid=76561198099990001
        )
        messages = self.sent(
            lambda: self.client.post(
                f"/api/tournaments/{self.tournament.pk}/import-csv/",
                {"rows": [{"steam_friend_id": "76561198099990001"}]},
                format="json",
            )
        )
        self.assert_tournament_update(messages, "members")

    def test_tournament_settings(self) -> None:
        messages = self.sent(
            lambda: self.client.patch(
                f"/api/tournaments/{self.tournament.pk}/",
                {"name": "Push Cup II"},
                format="json",
            )
        )
        self.assert_tournament_update(messages, "settings")

    def test_steam_link_and_unlink(self) -> None:
        Match.objects.create(
            match_id=7000096401,
            radiant_win=True,
            duration=2000,
            start_time=1704067200,
            game_mode=22,
            lobby_type=1,
            league_id=96401,
        )
        linked = self.sent(
            lambda: self.client.post(
                f"/api/steam/games/{self.game.pk}/link-match/",
                {"match_id": 7000096401},
                format="json",
            )
        )
        self.assert_bracket_update(linked, self.game.pk)
        unlinked = self.sent(
            lambda: self.client.delete(f"/api/steam/games/{self.game.pk}/unlink-match/")
        )
        self.assert_bracket_update(unlinked, self.game.pk)

    def test_herodraft_create(self) -> None:
        with mock.patch(
            "events.discord.tournament_dispatch.send_tournament_herodraft_links"
        ) as links:
            messages = self.sent(
                lambda: self.client.post(f"/api/games/{self.game.pk}/create-herodraft/")
            )
        links.delay.assert_called_once()
        self.assertTrue(HeroDraft.objects.filter(game=self.game).exists())
        self.assert_bracket_update(messages, self.game.pk)

    def test_herodraft_reset(self) -> None:
        draft = new_herodraft_for_game(self.game)
        messages = self.sent(
            lambda: self.client.post(f"/api/herodraft/{draft.pk}/reset/")
        )
        self.assert_bracket_update(messages, self.game.pk)


@override_settings(
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
)
class TournamentSocketUpdateTests(TransactionTestCase):
    def test_tournament_update_reaches_clients(self) -> None:
        application = URLRouter(
            [path("api/tournament/<int:tournament_id>/", TournamentConsumer.as_asgi())]
        )
        tournament = Tournament.objects.create(
            name="Socket Cup", date_played=timezone.now()
        )

        async def scenario() -> list[dict[str, Any]]:
            comm = WebsocketCommunicator(
                application, f"/api/tournament/{tournament.pk}/"
            )
            connected, _ = await comm.connect()
            self.assertTrue(connected)
            await comm.receive_json_from()
            layer = get_channel_layer()
            await layer.group_send(
                f"tournament_{tournament.pk}",
                {"type": "tournament.update", "kind": "team", "team_id": 5},
            )
            await layer.group_send(
                f"tournament_{tournament.pk}",
                {"type": "bracket.update", "game_id": None},
            )
            received = [await comm.receive_json_from() for _ in range(2)]
            await comm.disconnect()
            return received

        self.assertEqual(
            async_to_sync(scenario)(),
            [
                {"type": "tournament_update", "kind": "team", "team_id": 5},
                {"type": "bracket_update", "game_id": None},
            ],
        )

    def test_send_survives_a_failing_layer(self) -> None:
        layer = mock.Mock()
        layer.group_send = mock.AsyncMock(side_effect=RuntimeError("redis down"))
        with mock.patch("tournament.broadcast.get_channel_layer", return_value=layer):
            broadcast.send(1, {"type": "bracket.update", "game_id": None})
        layer.group_send.assert_awaited_once()


PUBLIC_ACTOR_KEYS: set[str] = {
    "pk",
    "username",
    "nickname",
    "discordNickname",
    "avatar",
    "avatarUrl",
}
EVENT_KEYS: set[str] = {"pk", "event_type", "payload", "actor", "created_at"}
PRIVATE_KEYS: set[str] = set(TournamentUserSerializer().fields) - PUBLIC_ACTOR_KEYS


def private_keys_in(obj: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(obj, dict):
        found |= PRIVATE_KEYS & set(obj)
        for value in obj.values():
            found |= private_keys_in(value)
    elif isinstance(obj, list):
        for item in obj:
            found |= private_keys_in(item)
    return found


def make_sensitive_user(username: str) -> CustomUser:
    n = CustomUser.objects.count() + 1
    return CustomUser.objects.create_user(
        username=username,
        password="x",
        discordId=f"9900000000000{n:05d}",
        discordNickname=f"{username} display",
        steamid=76561197960287930 + n,
        positions=PositionsModel.objects.create(),
        steam_account_verified_at=timezone.now(),
    )


DRAFT_EVENT_PAYLOAD: dict[str, Any] = {
    "pk": 9,
    "event_type": "player_picked",
    "payload": {"round": 1},
}


@override_settings(
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
)
class TournamentDraftEventFrameTests(TransactionTestCase):
    def setUp(self) -> None:
        self.tournament = Tournament.objects.create(
            name="Frame Cup", date_played=timezone.now()
        )
        self.application = URLRouter(
            [path("api/tournament/<int:tournament_id>/", TournamentConsumer.as_asgi())]
        )

    def initial_frame(self) -> dict[str, Any]:
        async def scenario() -> dict[str, Any]:
            comm = WebsocketCommunicator(
                self.application, f"/api/tournament/{self.tournament.pk}/"
            )
            connected, _ = await comm.connect()
            self.assertTrue(connected)
            frame = await comm.receive_json_from()
            await comm.disconnect()
            return frame

        return async_to_sync(scenario)()

    def receive_frames_after(
        self, trigger: Callable[[], Awaitable[None]], count: int
    ) -> list[dict[str, Any]]:
        async def scenario() -> list[dict[str, Any]]:
            comm = WebsocketCommunicator(
                self.application, f"/api/tournament/{self.tournament.pk}/"
            )
            connected, _ = await comm.connect()
            self.assertTrue(connected)
            await comm.receive_json_from()
            await trigger()
            frames = [await comm.receive_json_from() for _ in range(count)]
            await comm.disconnect()
            return frames

        return async_to_sync(scenario)()

    def receive_after(self, trigger: Callable[[], Awaitable[None]]) -> dict[str, Any]:
        return self.receive_frames_after(trigger, 1)[0]

    def frame_for(self, message: dict[str, Any]) -> dict[str, Any]:
        async def send() -> None:
            await get_channel_layer().group_send(
                f"tournament_{self.tournament.pk}", message
            )

        return self.receive_after(send)

    def test_stub_state_forwards_pk_only(self) -> None:
        frame = self.frame_for(
            {
                "type": "draft.event",
                "payload": DRAFT_EVENT_PAYLOAD,
                "draft_state": {"pk": 123},
            }
        )
        self.assertEqual(
            frame,
            {
                "type": "draft_event",
                "event": DRAFT_EVENT_PAYLOAD,
                "draft_state": {"pk": 123},
            },
        )

    def test_legacy_full_state_is_reduced_to_pk(self) -> None:
        full = {
            "pk": 123,
            "draft_rounds": [],
            "_users": {"7": {"pk": 7, "username": "x"}},
            "organization_pk": 1,
        }
        frame = self.frame_for(
            {"type": "draft.event", "payload": DRAFT_EVENT_PAYLOAD, "draft_state": full}
        )
        self.assertEqual(
            frame,
            {
                "type": "draft_event",
                "event": DRAFT_EVENT_PAYLOAD,
                "draft_state": {"pk": 123},
            },
        )
        self.assertNotIn("_users", json.dumps(frame))

    def test_no_state_sends_event_only(self) -> None:
        frame = self.frame_for({"type": "draft.event", "payload": DRAFT_EVENT_PAYLOAD})
        self.assertEqual(frame, {"type": "draft_event", "event": DRAFT_EVENT_PAYLOAD})

    def test_state_without_pk_sends_event_only(self) -> None:
        for state in (None, {}, {"draft_rounds": []}):
            with self.subTest(state=state):
                frame = self.frame_for(
                    {
                        "type": "draft.event",
                        "payload": DRAFT_EVENT_PAYLOAD,
                        "draft_state": state,
                    }
                )
                self.assertEqual(
                    frame, {"type": "draft_event", "event": DRAFT_EVENT_PAYLOAD}
                )

    @override_settings(CACHEOPS_ENABLED=False)
    def test_real_broadcast_sends_public_actor(self) -> None:
        users = [
            CustomUser.objects.create_user(username=f"frame_u{i}", password="x")
            for i in range(3)
        ]
        self.tournament.users.set(users)
        DraftOptions.ensure_for(self.tournament, timer_enabled=False)
        draft = Draft.objects.create(tournament=self.tournament, draft_style="shuffle")
        event = DraftEvent.objects.create(
            draft=draft,
            event_type="player_picked",
            payload={"round": 1},
            actor=make_sensitive_user("frame_actor"),
        )

        async def send() -> None:
            await database_sync_to_async(broadcast_event)(event)

        frame = self.receive_after(send)
        self.assertEqual(set(frame), {"type", "event", "draft_state"})
        self.assertEqual(set(frame["event"]), EVENT_KEYS)
        self.assertEqual(set(frame["event"]["actor"]), PUBLIC_ACTOR_KEYS)
        self.assertEqual(private_keys_in(frame), set())
        self.assertEqual(
            frame["event"],
            json.loads(
                json.dumps(
                    PublicDraftEventSerializer(event).data, cls=DjangoJSONEncoder
                )
            ),
        )
        self.assertEqual(frame["draft_state"], {"pk": draft.pk})
        self.assertLess(len(json.dumps(frame)), 2048)

    @override_settings(CACHEOPS_ENABLED=False)
    def test_initial_events_send_public_actor(self) -> None:
        DraftOptions.ensure_for(self.tournament, timer_enabled=False)
        draft = Draft.objects.create(tournament=self.tournament, draft_style="shuffle")
        actor_event = DraftEvent.objects.create(
            draft=draft,
            event_type="player_picked",
            payload={"round": 1},
            actor=make_sensitive_user("initial_actor"),
        )
        system_event = DraftEvent.objects.create(
            draft=draft, event_type="draft_completed", payload={}
        )

        frame = self.initial_frame()
        self.assertEqual(frame["type"], "initial_events")
        events = {event["pk"]: event for event in frame["events"]}
        self.assertEqual(set(events), {actor_event.pk, system_event.pk})
        for event in events.values():
            self.assertEqual(set(event), EVENT_KEYS)
        self.assertEqual(set(events[actor_event.pk]["actor"]), PUBLIC_ACTOR_KEYS)
        self.assertIsNone(events[system_event.pk]["actor"])
        self.assertEqual(private_keys_in(frame), set())

    @override_settings(CACHEOPS_ENABLED=False)
    def test_recent_draft_events_returns_public_actor(self) -> None:
        draft = Draft.objects.create(tournament=self.tournament, draft_style="shuffle")
        for i in range(2):
            DraftEvent.objects.create(
                draft=draft,
                event_type="player_picked",
                payload={"round": i + 1},
                actor=make_sensitive_user(f"recent_actor_{i}"),
            )
        events = recent_draft_events(self.tournament.pk)
        self.assertEqual(len(events), 2)
        for event in events:
            self.assertEqual(set(event["actor"]), PUBLIC_ACTOR_KEYS)
        self.assertEqual(private_keys_in(list(events)), set())

    def test_public_serializers_shape(self) -> None:
        draft = Draft.objects.create(tournament=self.tournament, draft_style="shuffle")
        actor = make_sensitive_user("shape_actor")
        event = DraftEvent.objects.create(
            draft=draft, event_type="player_picked", payload={}, actor=actor
        )
        data = PublicDraftEventSerializer(event).data
        self.assertEqual(set(data), EVENT_KEYS)
        self.assertEqual(set(data["actor"]), PUBLIC_ACTOR_KEYS)
        self.assertEqual(PUBLIC_ACTOR_KEYS, set(PUBLIC_EVENT_ACTOR_FIELDS))
        self.assertEqual(PRIVATE_EVENT_USER_FIELDS, PRIVATE_KEYS)
        full = TournamentUserSerializer(actor).data
        for key in PUBLIC_ACTOR_KEYS:
            with self.subTest(key=key):
                self.assertEqual(data["actor"][key], full[key])

    def full_user(self, username: str) -> dict[str, Any]:
        return json.loads(
            json.dumps(
                TournamentUserSerializer(make_sensitive_user(username)).data,
                cls=DjangoJSONEncoder,
            )
        )

    def full_event(self) -> dict[str, Any]:
        user = self.full_user("guard_user")
        return {
            **DRAFT_EVENT_PAYLOAD,
            "actor": user,
            "internal": 1,
            "payload": {"who": user, "teams": [{"captain": user}]},
        }

    def test_guard_reduces_full_event_on_draft_event_path(self) -> None:
        event = self.full_event()
        frame = self.frame_for({"type": "draft.event", "payload": event})
        self.assertNotIn("internal", frame["event"])
        self.assertEqual(set(frame["event"]), set(DRAFT_EVENT_PAYLOAD) | {"actor"})
        self.assertEqual(set(frame["event"]["actor"]), PUBLIC_ACTOR_KEYS)
        self.assertEqual(private_keys_in(frame), set())
        self.assertEqual(
            frame["event"]["payload"]["who"]["username"], event["actor"]["username"]
        )
        self.assertEqual(
            frame["event"]["payload"]["teams"][0]["captain"]["username"],
            event["actor"]["username"],
        )

    def test_guard_reduces_initial_events_on_connect_path(self) -> None:
        event = self.full_event()
        with mock.patch(
            "tournament.consumers.recent_draft_events", return_value=[event]
        ):
            frame = self.initial_frame()
        self.assertEqual(frame["type"], "initial_events")
        self.assertEqual(len(frame["events"]), 1)
        self.assertNotIn("internal", frame["events"][0])
        self.assertEqual(set(frame["events"][0]["actor"]), PUBLIC_ACTOR_KEYS)
        self.assertEqual(private_keys_in(frame), set())

    def test_guard_keeps_null_actor(self) -> None:
        frame = self.frame_for(
            {"type": "draft.event", "payload": {**DRAFT_EVENT_PAYLOAD, "actor": None}}
        )
        self.assertIn("actor", frame["event"])
        self.assertIsNone(frame["event"]["actor"])

    def test_guard_does_not_add_missing_keys(self) -> None:
        frame = self.frame_for({"type": "draft.event", "payload": DRAFT_EVENT_PAYLOAD})
        self.assertEqual(frame["event"], DRAFT_EVENT_PAYLOAD)

    def test_guard_tolerates_non_dict_payload(self) -> None:
        user = self.full_user("guard_list_user")
        for payload in (None, [user]):
            with self.subTest(payload=type(payload).__name__):
                frame = self.frame_for(
                    {
                        "type": "draft.event",
                        "payload": {**DRAFT_EVENT_PAYLOAD, "payload": payload},
                    }
                )
                self.assertEqual(private_keys_in(frame), set())
                if payload is None:
                    self.assertIsNone(frame["event"]["payload"])
                else:
                    self.assertEqual(
                        frame["event"]["payload"][0]["username"], user["username"]
                    )

    def shuffle_draft_with_teams(self) -> tuple[Draft, list[Team]]:
        captains = [make_sensitive_user(f"writer_cap{i}") for i in range(2)]
        self.tournament.users.set(captains)
        teams = []
        for i, captain in enumerate(captains):
            team = Team.objects.create(
                tournament=self.tournament, name=f"Writer {i}", captain=captain
            )
            team.members.add(captain)
            teams.append(team)
        DraftOptions.ensure_for(self.tournament, timer_enabled=False)
        draft = Draft.objects.create(tournament=self.tournament, draft_style="shuffle")
        return draft, teams

    @override_settings(CACHEOPS_ENABLED=False)
    def test_player_picked_writer_frame_is_public(self) -> None:
        draft, teams = self.shuffle_draft_with_teams()
        draft_round = DraftRound.objects.create(
            draft=draft, captain=teams[0].captain, pick_number=1, pick_phase=1
        )
        picked = make_sensitive_user("writer_picked")
        self.tournament.users.add(picked)
        actor = make_sensitive_user("writer_staff")
        actor.is_staff = True
        actor.save(update_fields=["is_staff"])

        async def trigger() -> None:
            await database_sync_to_async(_record_picked_event)(
                draft, draft_round, teams[0], picked, actor
            )

        frame = self.receive_after(trigger)
        self.assertEqual(frame["event"]["event_type"], "player_picked")
        self.assertEqual(set(frame["event"]["actor"]), PUBLIC_ACTOR_KEYS)
        self.assertEqual(frame["event"]["actor"]["pk"], actor.pk)
        self.assertEqual(private_keys_in(frame), set())
        self.assertEqual(
            set(frame["event"]["payload"]),
            {
                "pick_number",
                "captain_id",
                "captain_name",
                "captain_avatar_url",
                "picked_id",
                "picked_name",
                "picked_avatar_url",
                "team_id",
                "team_name",
            },
        )

    @override_settings(CACHEOPS_ENABLED=False)
    def test_captain_assigned_and_tie_roll_frames_are_public(self) -> None:
        draft, _teams = self.shuffle_draft_with_teams()
        draft_round = DraftRound.objects.create(
            draft=draft, captain=None, pick_number=1, pick_phase=1
        )

        async def trigger() -> None:
            await database_sync_to_async(reassign_round_captain)(
                draft, draft_round, set()
            )

        frames = self.receive_frames_after(trigger, 2)
        self.assertEqual(
            [f["event"]["event_type"] for f in frames], ["captain_assigned", "tie_roll"]
        )
        for frame in frames:
            with self.subTest(event_type=frame["event"]["event_type"]):
                self.assertEqual(set(frame["event"]), EVENT_KEYS)
                self.assertIsNone(frame["event"]["actor"])
                self.assertEqual(private_keys_in(frame), set())
        self.assertEqual(
            set(frames[0]["event"]["payload"]),
            {
                "pick_number",
                "captain_id",
                "captain_name",
                "captain_avatar_url",
                "team_id",
                "team_name",
                "team_mmr",
            },
        )
