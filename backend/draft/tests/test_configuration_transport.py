import json
import subprocess
import sys
from contextvars import Context
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import patch

from asgiref.sync import async_to_sync
from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import AnonymousUser
from django.db import connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import path
from rest_framework.test import APIClient
from structlog.testing import capture_logs

from app.models import CustomUser
from draft.catalogs.export_archive import archive
from draft.catalogs.fixture_profiles import synthetic_registry
from draft.catalogs.registry import get_registry
from draft.consumers.hero import HeroDraftConsumer
from draft.models import HeroDraft
from draft.serializers.hero import HeroDraftSerializer
from draft.services.configuration.creation import create_draft_for_game
from draft.services.configuration.registry import (
    RegistrySubject,
    bind_fixture_subject,
    unbind_fixture_subject,
)
from draft.services.configuration.reset import reset_for_staff
from draft.services.hero_broadcast import broadcast_herodraft_state
from draft.tests.ws_helpers import disconnect_and_wait, read_until_type
from tournament.models import Game, Team, Tournament

FIXTURE_PATH = Path(__file__).parent / "fixtures/configuration_full_state.json"
CATALOGS_PATH = Path(__file__).resolve().parents[1] / "catalogs"


class ConfigurationOptionsTests(TestCase):
    def test_public_deadlock_options_are_served_without_network(self) -> None:
        with patch("socket.socket.connect", side_effect=AssertionError("network")):
            response = APIClient().get("/api/herodraft/options/?game_type=2")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body, get_registry().options(2).model_dump(mode="json"))
        self.assertEqual(
            [p["key"] for p in body["presets"]], ["deadlock-16", "deadlock-18"]
        )
        self.assertEqual([c["key"] for c in body["catalogs"]], ["deadlock"])
        self.assertEqual(body["availability"], "supported")
        self.assertEqual({b["kind"] for b in body["blockers"]}, {"coverage"})
        self.assertNotIn("candidates", body)

    def test_invalid_query_is_field_level_400_never_dota(self) -> None:
        for value in (None, "", "true", "1.0", "-1", "3", "01", " 1", "1&game_type=2"):
            with self.subTest(value=value):
                query = "" if value is None else f"?game_type={value}"
                response = APIClient().get(f"/api/herodraft/options/{query}")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(set(response.json()), {"game_type"})

    @override_settings(TEST=False, DEBUG=False, RELEASE=True, NODE_ENV="prod")
    def test_production_options_ignore_forged_fixture_selectors(self) -> None:
        with patch("draft.services.configuration.registry.get_redis_client") as redis:
            response = APIClient().get(
                "/api/herodraft/options/?game_type=1&registry=synthetic-v2",
                HTTP_X_REGISTRY="synthetic-v2",
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), get_registry().options(1).model_dump(mode="json")
        )
        redis.assert_not_called()


class TransportFixture:
    owner: Tournament
    game: Game
    captains: list[CustomUser]
    staff: CustomUser

    def setUp(self) -> None:
        self.owner = Tournament.objects.create(
            name="Transport", date_played=date.today()
        )
        self.captains = [
            CustomUser.objects.create_user(username=f"transport{i}") for i in range(2)
        ]
        teams = [
            Team.objects.create(
                tournament=self.owner, name=f"Transport {i}", captain=cap
            )
            for i, cap in enumerate(self.captains)
        ]
        for team, captain in zip(teams, self.captains, strict=True):
            team.members.add(captain)
        self.game = Game.objects.create(
            tournament=self.owner, radiant_team=teams[0], dire_team=teams[1]
        )
        self.staff = CustomUser.objects.create_user(
            username="transport_staff", is_staff=True
        )

    def configure_synthetic(self) -> None:
        self.owner.game_type = 2
        self.owner.people_per_team = 6
        self.owner.save()
        options = self.owner.get_draft_options(fresh=True)
        options.hero_draft_config = {
            "schema_version": 1,
            "preset_key": "synthetic-deadlock-16",
            "preset_version": "1",
        }
        options.save()
        subject = RegistrySubject(kind="game", pk=self.game.pk)
        bind_fixture_subject(subject, "synthetic-v1")
        self.addCleanup(unbind_fixture_subject, subject)

    def make(self, synthetic: bool = False) -> HeroDraft:
        if synthetic:
            self.configure_synthetic()
        return create_draft_for_game(self.game.pk)

    def get_state(self, draft: HeroDraft) -> dict[str, Any]:
        response = APIClient().get(f"/api/herodraft/{draft.pk}/")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def assert_config(self, state: dict[str, Any], draft: HeroDraft) -> None:
        self.assertEqual(state.get("draft_config"), draft.draft_config)
        self.assertEqual(
            state.get("configuration_revision"), draft.configuration_revision
        )
        self.assertIsNone(state.get("configuration_error"))
        for key in ("chat", "messages", "chat_history"):
            self.assertNotIn(key, state)


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class ConfigurationStateTests(TransportFixture, TestCase):
    def test_fresh_rest_bound_synthetic_and_public_options(self) -> None:
        draft = self.make(synthetic=True)
        self.assert_config(Context().run(self.get_state, draft), draft)
        response = APIClient().get("/api/herodraft/options/?game_type=2")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [p["key"] for p in response.json()["presets"]],
            ["deadlock-16", "deadlock-18"],
        )

    def test_unbound_copy_and_corrupt_state_are_neutral_with_structured_defect(
        self,
    ) -> None:
        draft = self.make(synthetic=True)
        unbind_fixture_subject(RegistrySubject(kind="game", pk=self.game.pk))
        for raw in (draft.draft_config, {"schema_version": 99}):
            with connection.cursor() as cursor:
                cursor.execute(
                    f"UPDATE {connection.ops.quote_name(HeroDraft._meta.db_table)} SET draft_config = %s WHERE id = %s",
                    [json.dumps(raw), draft.pk],
                )
            with capture_logs() as logs:
                state = Context().run(self.get_state, draft)
            self.assertIsNone(state.get("draft_config"))
            self.assertEqual(state.get("configuration_revision"), 1)
            error = state.get("configuration_error")
            self.assertIsNotNone(error)
            self.assertEqual(
                error["detail"],
                "Draft configuration could not be read. Reconnect to request the latest state.",
            )
            defects = [
                entry
                for entry in logs
                if entry["event"] == "draft_configuration_unreadable"
            ]
            self.assertEqual(len(defects), 1)
            self.assertEqual(
                (defects[0]["system"], defects[0]["subsystem"]),
                ("herodraft", "configuration"),
            )
            self.assertNotIn("draft_config", defects[0])

    def test_dota_rest_lifecycle(self) -> None:
        self.rest_lifecycle()

    def test_synthetic_rest_lifecycle(self) -> None:
        self.configure_synthetic()
        self.rest_lifecycle()

    def rest_lifecycle(self) -> None:
        client = APIClient()
        client.force_authenticate(self.staff)
        response = client.post(
            f"/api/games/{self.game.pk}/create-herodraft/", {}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        draft = HeroDraft.objects.nocache().get(game=self.game)
        self.assert_config(response.json(), draft)
        for cap in self.captains:
            client.force_authenticate(cap)
            response = client.post(
                f"/api/herodraft/{draft.pk}/set-ready/",
                {"is_ready": True},
                format="json",
            )
            self.assertEqual(response.status_code, 200, response.data)
            self.assert_config(response.json(), draft)
        response = client.post(
            f"/api/herodraft/{draft.pk}/trigger-roll/", {}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assert_config(response.json(), draft)
        draft.refresh_from_db()
        winner = draft.roll_winner
        loser = draft.draft_teams.exclude(pk=winner.pk).get()
        for team, choice_type, value in (
            (winner, "pick_order", "first"),
            (loser, "side", "radiant"),
        ):
            client.force_authenticate(team.tournament_team.captain)
            response = client.post(
                f"/api/herodraft/{draft.pk}/submit-choice/",
                {"choice_type": choice_type, "value": value},
                format="json",
            )
            self.assertEqual(response.status_code, 200, response.data)
            self.assert_config(response.json(), draft)
        draft.refresh_from_db()
        active = draft.rounds.get(state="active")
        client.force_authenticate(active.draft_team.tournament_team.captain)
        response = client.post(
            f"/api/herodraft/{draft.pk}/submit-pick/", {"hero_id": 1}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assert_config(response.json(), draft)
        for control in ("pause", "resume"):
            response = client.post(
                f"/api/herodraft/{draft.pk}/{control}/", {}, format="json"
            )
            self.assertEqual(response.status_code, 200, response.data)
            self.assert_config(response.json(), draft)
        client.force_authenticate(self.staff)
        response = client.post(f"/api/herodraft/{draft.pk}/reset/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        draft.refresh_from_db()
        self.assertEqual(draft.configuration_revision, 2)
        self.assert_config(response.json(), draft)

    def test_shared_drf_wire_fixture(self) -> None:
        fixture = json.loads(FIXTURE_PATH.read_text())
        draft = HeroDraft.objects.create(game=Game.objects.create())
        state = dict(HeroDraftSerializer(draft).data)
        for key in ("id", "pk", "game", "created_at", "updated_at"):
            state[key] = fixture[key]
        self.assertEqual(state, fixture)


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class ConfigurationSocketTests(TransportFixture, TransactionTestCase):
    def test_fresh_connect_reconnect_and_reset_full_state(self) -> None:
        draft = self.make(synthetic=True)
        async_to_sync(self.connections)(draft)

    async def connections(self, draft: HeroDraft) -> None:
        app = URLRouter(
            [path("api/herodraft/<int:draft_id>/", HeroDraftConsumer.as_asgi())]
        )
        for _ in range(2):
            comm = WebsocketCommunicator(app, f"/api/herodraft/{draft.pk}/")
            comm.scope["user"] = AnonymousUser()
            connected, _ = await comm.connect()
            self.assertTrue(connected)
            try:
                initial = await read_until_type(comm, "initial_state")
                self.assert_config(initial["draft_state"], draft)
                draft = await database_sync_to_async(self.reset_and_broadcast)(draft.pk)
                event = await read_until_type(comm, "herodraft_event")
                self.assertEqual(event["event_type"], "draft_reset")
                self.assert_config(event["draft_state"], draft)
            finally:
                await disconnect_and_wait(comm)

    def reset_and_broadcast(self, draft_id: int) -> HeroDraft:
        draft = reset_for_staff(draft_id)
        broadcast_herodraft_state(draft, "draft_reset")
        return draft

    def test_unbound_socket_returns_neutral_state(self) -> None:
        draft = self.make(synthetic=True)
        unbind_fixture_subject(RegistrySubject(kind="game", pk=self.game.pk))
        async_to_sync(self.neutral_connection)(draft.pk)

    async def neutral_connection(self, draft_id: int) -> None:
        app = URLRouter(
            [path("api/herodraft/<int:draft_id>/", HeroDraftConsumer.as_asgi())]
        )
        comm = WebsocketCommunicator(app, f"/api/herodraft/{draft_id}/")
        comm.scope["user"] = AnonymousUser()
        self.assertTrue((await comm.connect())[0])
        try:
            initial = await read_until_type(comm, "initial_state")
            self.assertIsNone(initial["draft_state"].get("draft_config"))
            self.assertEqual(
                initial["draft_state"].get("configuration_error", {}).get("code"),
                "unknown_configuration",
            )
        finally:
            await disconnect_and_wait(comm)

    def test_broadcast_serializes_persisted_reset_revision(self) -> None:
        draft = self.make(synthetic=True)
        layer = get_channel_layer()
        channel = async_to_sync(layer.new_channel)()
        group = f"herodraft_{draft.pk}"
        async_to_sync(layer.group_add)(group, channel)
        self.addCleanup(async_to_sync(layer.group_discard), group, channel)
        broadcast_herodraft_state(draft, "draft_reset")
        payload = async_to_sync(layer.receive)(channel)
        self.assert_config(payload["draft_state"], draft)


class ConfigurationExportTests(SimpleTestCase):
    def test_exporters_run_without_django_and_emit_common_bundle(self) -> None:
        for filename, command in (
            ("export_schema.py", "gen-herodraft-config"),
            ("export_archive.py", "gen-herodraft-archive"),
        ):
            with self.subTest(filename=filename):
                result = subprocess.run(
                    [sys.executable, "-I", str(CATALOGS_PATH / filename)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                bundle = json.loads(result.stdout)
                self.assertEqual(bundle["version"], 1)
                self.assertEqual(bundle["regen"], f"just py::{command}")
                self.assertIn("$defs", bundle["schema"])

    def test_archive_keeps_old_dota_versions_across_bump(self) -> None:
        before = next(g for g in archive(get_registry()).games if g.game_type == 1)
        after = next(
            g
            for g in archive(synthetic_registry("synthetic-v2")).games
            if g.game_type == 1
        )
        self.assertTrue(
            set(c.catalog_version for c in after.configurations) >= {"1", "2"}
        )
        self.assertIn(before.configurations[0], after.configurations)
        self.assertTrue(all(c.game_type == 1 for c in after.catalogs))
        self.assertTrue(all(c.game_type == 1 for c in after.configurations))
