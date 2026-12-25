import os
from datetime import date
from unittest.mock import patch

from django.test import LiveServerTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from common.internal_client import transport
from discordbot.internal_client.discord_state import create_message_log
from discordbot.models import DiscordMessageLog
from tournament.models import Game, Team, Tournament

TOKEN = "test-internal-token"
HEADERS = {"HTTP_X_INTERNAL_TOKEN": TOKEN}


class InternalAuthGateTest(TestCase):
    """All internal endpoints reject unauthenticated requests."""

    def test_rejects_no_token(self):
        c = APIClient()
        resp = c.post("/api/internal/discord/message-log/", {}, format="json")
        self.assertEqual(resp.status_code, 403)

    @override_settings(INTERNAL_SERVICE_TOKEN=TOKEN)
    def test_rejects_wrong_token(self):
        c = APIClient()
        resp = c.post(
            "/api/internal/discord/message-log/",
            {},
            format="json",
            HTTP_X_INTERNAL_TOKEN="wrong",
        )
        self.assertEqual(resp.status_code, 403)


@override_settings(INTERNAL_SERVICE_TOKEN=TOKEN)
class DiscordMessageLogEndpointTest(TestCase):
    def test_create(self):
        c = APIClient()
        resp = c.post(
            "/api/internal/discord/message-log/",
            {
                "channel_id": "123",
                "source": "event_announcement",
                "source_id": 1,
                "embed_data": {"title": "Test Embed"},
                "discord_message_id": "789",
                "status_code": 200,
                "success": True,
            },
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 201)
        self.assertIn("id", resp.json())

    def test_missing_required_field(self):
        c = APIClient()
        resp = c.post(
            "/api/internal/discord/message-log/",
            {"channel_id": "123"},  # missing source, source_id, embed_data
            format="json",
            **HEADERS,
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Missing required fields", resp.json()["error"])


@override_settings(INTERNAL_SERVICE_TOKEN=TOKEN)
class InternalClientIntegrationTest(LiveServerTestCase):
    """Real HTTP integration: internal_client -> actual HTTP -> endpoint -> DB."""

    def test_create_message_log_full_chain(self):
        old_url = transport.INTERNAL_API_URL
        transport.INTERNAL_API_URL = f"{self.live_server_url}/api/internal"
        try:
            # Client reads token from env; server reads via override_settings.
            with patch.dict(os.environ, {"INTERNAL_SERVICE_TOKEN": TOKEN}):
                resp = create_message_log(
                    channel_id="live-integration-test",
                    source="test_integration",
                    source_id=1,
                    embed_data={"title": "Integration Test"},
                    status_code=200,
                    success=True,
                )
            self.assertIsNotNone(resp)
            self.assertEqual(resp.status_code, 201)
            self.assertTrue(
                DiscordMessageLog.objects.filter(
                    channel_id="live-integration-test"
                ).exists()
            )
        finally:
            transport.INTERNAL_API_URL = old_url


@override_settings(INTERNAL_SERVICE_TOKEN=TOKEN)
class AutoHeroDraftGamesEndpointTest(TestCase):
    """list_auto_herodraft_games returns every game the sweep should draft."""

    URL = "/api/internal/tournaments/auto-herodraft-games/"

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.credentials(**HEADERS)
        self.n = 0

        def team(tournament: Tournament, captain: bool = True) -> Team:
            self.n += 1
            cap = (
                CustomUser.objects.create_user(username=f"cap{self.n}", password="pw")
                if captain
                else None
            )
            return Team.objects.create(
                name=f"T{self.n}", captain=cap, tournament=tournament
            )

        def tournament(**kwargs: object) -> Tournament:
            return Tournament.objects.create(
                name="T", date_played=date.today(), **kwargs
            )

        def game(t: Tournament, radiant: Team | None, dire: Team | None) -> Game:
            return Game.objects.create(
                tournament=t, radiant_team=radiant, dire_team=dire
            )

        self.on = tournament(auto_create_hero_drafts=True, state="in_progress")
        self.ready = game(self.on, team(self.on), team(self.on))
        self.one_team = game(self.on, team(self.on), None)
        self.no_captain = game(self.on, team(self.on), team(self.on, captain=False))

        off = tournament(auto_create_hero_drafts=False, state="in_progress")
        self.flag_off = game(off, team(off), team(off))

        future = tournament(auto_create_hero_drafts=True, state="future")
        self.not_started = game(future, team(future), team(future))

        past = tournament(auto_create_hero_drafts=True, state="past")
        self.past = game(past, team(past), team(past))

        drafted_t = tournament(auto_create_hero_drafts=True, state="in_progress")
        self.drafted = game(drafted_t, team(drafted_t), team(drafted_t))
        self.client.post(f"/api/internal/games/{self.drafted.pk}/create-herodraft/", {})

    def test_returns_only_games_ready_for_a_draft(self) -> None:
        resp = self.client.get(self.URL)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([g["id"] for g in resp.json()], [self.ready.pk])

    def test_row_carries_tournament_and_link_flag(self) -> None:
        row = self.client.get(self.URL).json()[0]
        self.assertEqual(row["tournament_id"], self.on.pk)
        self.assertTrue(row["discord_send_herodraft_link"])
        self.assertTrue(row["has_captains"])
