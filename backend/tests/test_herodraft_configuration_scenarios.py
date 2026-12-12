from contextvars import Context
from datetime import timedelta
from threading import Thread
from typing import Any
from unittest.mock import patch

from asgiref.sync import async_to_sync
from django.test import TransactionTestCase, override_settings
from django.urls import include, path
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from backend import urls as backend_urls
from common.redis_client import get_redis_client
from draft.catalogs.registry import get_registry
from draft.catalogs.validation import ConfigurationError, validate_snapshot
from draft.models import HeroDraft, HeroDraftEvent
from draft.services.configuration.registry import (
    RegistrySubject,
    fixture_binding_key,
    registry_for_subject,
)
from draft.services.configuration.resolution import configuration_for_new_game
from draft.tasks import draft_tick, hero_tick
from events.models import Event, EventRepeater, OrgEventDefaults
from league.models import League
from org.models import Organization
from tests.populate.constants import DTX_STEAM_LEAGUE_ID
from tests.populate.demo import populate_demo_herodraft_tournament
from tournament.models import Game, Tournament

URL = "/api/tests/herodraft-configuration/scenario/"
urlpatterns = [
    path("api/tests/", include("tests.urls")),
    *backend_urls.urlpatterns,
]


@override_settings(
    TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test", ROOT_URLCONF=__name__
)
class ConfigurationScenarioTests(TransactionTestCase):
    def setUp(self) -> None:
        draft_tick.stop_all_broadcasters()
        self.addCleanup(draft_tick.stop_all_broadcasters)
        self.scenarios: list[dict[str, Any]] = []
        self.addCleanup(self.cleanup_scenarios)

    def cleanup_scenarios(self) -> None:
        draft_tick.stop_all_broadcasters()
        for scenario in self.scenarios:
            response = APIClient().delete(
                URL, {"cleanup_token": scenario["cleanup_token"]}, format="json"
            )
            self.assertEqual(response.status_code, 204, response.data)

    def scenario(self, kind: str = "deadlock_collision") -> dict[str, Any]:
        response = APIClient().post(URL, {"kind": kind}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.scenarios.append(response.data)
        return response.data

    def post(self, user_id: int, path: str, body: dict[str, Any] | None = None) -> Any:
        client = APIClient()
        client.force_authenticate(CustomUser.objects.get(pk=user_id))
        response = client.post(path, body or {}, format="json")
        self.assertIn(response.status_code, (200, 201), response.data)
        return response.data

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self.post(
            data["staff_id"], f'/api/games/{data["game_id"]}/create-herodraft/'
        )

    def start(self, data: dict[str, Any], draft: dict[str, Any]) -> dict[str, Any]:
        path = f'/api/herodraft/{draft["pk"]}'
        for captain in data["captain_ids"]:
            self.post(captain, f"{path}/set-ready/")
        rolled = self.post(data["captain_ids"][0], f"{path}/trigger-roll/")
        winner = rolled["roll_winner"]["captain"]["pk"]
        loser = next(pk for pk in data["captain_ids"] if pk != winner)
        self.post(
            winner,
            f"{path}/submit-choice/",
            {"choice_type": "pick_order", "value": "first"},
        )
        return self.post(
            loser, f"{path}/submit-choice/", {"choice_type": "side", "value": "radiant"}
        )

    def test_setup_only_creates_dedicated_roots_and_teardown_unbinds(self) -> None:
        unrelated = Tournament.objects.create(
            name="Unrelated", date_played=timezone.now()
        )
        before = Tournament.objects.nocache().filter(pk=unrelated.pk).values().get()
        data = self.scenario()
        self.assertIsNone(data["draft_id"])
        self.assertFalse(HeroDraft.objects.filter(game_id=data["game_id"]).exists())
        self.assertEqual(data["configuration_revision"], 1)
        self.assertEqual(data["draft_config"]["game_type"], 2)
        self.assertIn(1, data["draft_config"]["eligible_hero_ids"])
        self.assertFalse(
            [p for p in get_registry().options(2).presets if "synthetic" in p.key]
        )
        self.assertEqual(
            registry_for_subject(RegistrySubject("tournament", unrelated.pk)),
            get_registry(),
        )
        self.assertEqual(
            Tournament.objects.nocache().filter(pk=unrelated.pk).values().get(), before
        )
        event = Event.objects.get(pk=data["event_id"])
        options = event.tournament.get_draft_options(fresh=True)
        self.assertEqual(options.hero_draft_config, event.hero_draft_config)
        self.assertEqual(event.tournament.people_per_team, 6)
        response = APIClient().delete(
            URL, {"cleanup_token": data["cleanup_token"]}, format="json"
        )
        self.assertEqual(response.status_code, 204)
        self.scenarios.remove(data)
        self.assertFalse(
            get_redis_client().exists(
                fixture_binding_key(RegistrySubject("event", data["event_id"]))
            )
        )
        self.assertFalse(Tournament.objects.filter(pk=data["tournament_id"]).exists())
        self.assertTrue(Tournament.objects.filter(pk=unrelated.pk).exists())

    def test_deadlock_supported_scenario_creates_six_player_game(self) -> None:
        data = self.scenario("deadlock_supported")
        self.assertFalse(data["synthetic_only"])
        self.assertEqual(data["selection"]["preset_key"], "deadlock-18")
        self.assertEqual(data["draft_config"]["game_type"], 2)
        self.assertEqual(data["draft_config"]["catalog_key"], "deadlock")
        self.assertEqual(data["draft_config"]["team_size"], 6)
        self.assertFalse(
            get_redis_client().exists(
                fixture_binding_key(RegistrySubject("event", data["event_id"]))
            )
        )
        registry = registry_for_subject(RegistrySubject("game", data["game_id"]))
        self.assertIs(registry, get_registry())
        snapshot = validate_snapshot(data["draft_config"], registry=registry)
        self.assertEqual(registry.recognize(snapshot), snapshot)
        game = Game.objects.get(pk=data["game_id"])
        self.assertEqual(game.tournament.game_type, 2)
        self.assertEqual(
            [game.radiant_team.members.count(), game.dire_team.members.count()],
            [6, 6],
        )
        self.assertEqual(len(data["member_ids"]), 5)
        draft = self.create(data)
        self.assertEqual(draft["draft_config"], data["draft_config"])
        response = APIClient().delete(
            URL, {"cleanup_token": data["cleanup_token"]}, format="json"
        )
        self.assertEqual(response.status_code, 204)
        self.scenarios.remove(data)
        self.assertFalse(Tournament.objects.filter(pk=data["tournament_id"]).exists())
        self.assertFalse(Event.objects.filter(pk=data["event_id"]).exists())
        self.assertFalse(CustomUser.objects.filter(pk__in=data["captain_ids"]).exists())

    def test_deadlock_preset_controls_scenario_is_isolated_and_cleaned_up(
        self,
    ) -> None:
        other_orgs = set(Organization.objects.values_list("pk", flat=True))
        other_events = set(Event.objects.values_list("pk", flat=True))
        data = self.scenario("deadlock_preset_controls")
        selection = {
            "schema_version": 1,
            "preset_key": "deadlock-16",
            "preset_version": "1",
        }
        self.assertFalse(data["synthetic_only"])
        self.assertEqual(data["selection"], selection)
        self.assertNotIn(data["org_id"], other_orgs)
        org = Organization.objects.get(pk=data["org_id"])
        admin = CustomUser.objects.get(pk=data["org_admin_id"])
        self.assertFalse(admin.is_staff)
        self.assertTrue(org.admins.filter(pk=admin.pk).exists())
        defaults = OrgEventDefaults.objects.get(organization=org)
        self.assertEqual(
            (defaults.game_type, defaults.people_per_team, defaults.hero_draft_config),
            (2, 6, selection),
        )
        repeater = EventRepeater.objects.get(pk=data["repeater_id"])
        self.assertEqual(
            (
                repeater.organization_id,
                repeater.game_type,
                repeater.people_per_team,
                repeater.hero_draft_config,
                repeater.is_active,
            ),
            (org.pk, 2, 6, selection, False),
        )
        event = Event.objects.get(pk=data["event_id"])
        self.assertEqual(
            (event.organization_id, event.hero_draft_config),
            (org.pk, selection),
        )
        self.assertFalse(event.auto_create_hero_drafts)
        self.assertEqual(event.tournament_id, data["tournament_id"])
        game = Game.objects.get(pk=data["game_id"])
        self.assertEqual(
            [game.radiant_team.members.count(), game.dire_team.members.count()],
            [6, 6],
        )
        self.assertEqual(data["draft_config"]["sequence_source"]["key"], "deadlock-16")
        self.assertEqual(data["draft_config"]["team_size"], 6)
        five = Event.objects.get(pk=data["five_player_event_id"])
        self.assertEqual(
            (five.organization_id, five.game_type, five.people_per_team),
            (org.pk, 2, 5),
        )
        self.assertIsNone(five.hero_draft_config)
        self.assertIsNone(five.tournament_id)
        self.assertFalse(
            get_redis_client().exists(
                fixture_binding_key(RegistrySubject("event", data["event_id"]))
            )
        )
        client = APIClient()
        client.force_authenticate(admin)
        status = client.get(f"/api/events/defaults/?organization={org.pk}").data[
            "hero_draft_config_status"
        ]
        self.assertEqual((status["state"], status["code"]), ("current", None))
        self.assertEqual(
            set(Event.objects.exclude(organization=org).values_list("pk", flat=True)),
            other_events,
        )
        created = client.post(
            "/api/events/",
            {
                "organization": org.pk,
                "name": "Created in the fixture org",
                "scheduled_at": (timezone.now() + timedelta(days=2)).isoformat(),
                "game_type": 2,
                "people_per_team": 6,
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["hero_draft_config"], selection)
        extra = Tournament.objects.create(
            name="Created for a fixture event", date_played=timezone.now()
        )
        Event.objects.filter(pk=created.data["id"]).update(tournament=extra)
        response = APIClient().delete(
            URL, {"cleanup_token": data["cleanup_token"]}, format="json"
        )
        self.assertEqual(response.status_code, 204)
        self.scenarios.remove(data)
        self.assertFalse(Organization.objects.filter(pk=org.pk).exists())
        self.assertFalse(OrgEventDefaults.objects.filter(pk=defaults.pk).exists())
        self.assertFalse(EventRepeater.objects.filter(pk=repeater.pk).exists())
        self.assertFalse(
            Event.objects.filter(
                pk__in=[event.pk, five.pk, created.data["id"]]
            ).exists()
        )
        self.assertFalse(
            Tournament.objects.filter(pk__in=[data["tournament_id"], extra.pk]).exists()
        )
        self.assertFalse(CustomUser.objects.filter(pk=admin.pk).exists())
        self.assertEqual(
            set(Organization.objects.values_list("pk", flat=True)), other_orgs
        )

    def test_rejects_arbitrary_profiles_snapshots_and_cleanup_targets(self) -> None:
        before = Tournament.objects.count()
        for body in (
            {"kind": "invented"},
            {"kind": "supported", "draft_config": {}},
            {"kind": "supported", "game_id": 1},
            {"kind": "supported", "profile": "synthetic-v2"},
        ):
            response = APIClient().post(URL, body, format="json")
            self.assertEqual(response.status_code, 400)
        self.assertEqual(Tournament.objects.count(), before)
        self.assertEqual(
            APIClient()
            .delete(URL, {"cleanup_token": "forged"}, format="json")
            .status_code,
            400,
        )

    def test_test_and_release_guards(self) -> None:
        for settings in (
            {"TEST": False},
            {"RELEASE": True},
            {"DEBUG": False},
            {"NODE_ENV": "prod"},
        ):
            with self.subTest(settings=settings), override_settings(**settings):
                self.assertEqual(
                    APIClient()
                    .post(URL, {"kind": "supported"}, format="json")
                    .status_code,
                    404,
                )

    def test_fresh_regular_requests_create_choose_pick_reset_and_background_timeout(
        self,
    ) -> None:
        data = self.scenario()
        draft = self.create(data)
        pk = draft["pk"]
        fetched = APIClient().get(f"/api/herodraft/{pk}/")
        self.assertEqual(fetched.data["draft_config"], data["draft_config"])
        self.assertEqual(fetched.data["configuration_revision"], 1)
        self.start(data, draft)
        stored = HeroDraft.objects.nocache().get(pk=pk)
        active = stored.rounds.get(state="active")
        self.post(
            active.draft_team.captain.pk,
            f"/api/herodraft/{pk}/submit-pick/",
            {"hero_id": 1},
        )
        stored.timer_enabled = True
        stored.save(update_fields=["timer_enabled"])
        active = stored.rounds.get(state="active")
        active.started_at = timezone.now() - timedelta(hours=1)
        active.save(update_fields=["started_at"])
        outcomes: list[object] = []

        def timeout() -> None:
            outcomes.append(async_to_sync(hero_tick.check_timeout_outcome)(pk))

        thread = Thread(target=Context().run, args=(timeout,))
        thread.start()
        thread.join(timeout=10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(outcomes), 1)
        active.refresh_from_db()
        self.assertEqual(active.state, "completed")
        self.assertIn(active.hero_id, data["draft_config"]["eligible_hero_ids"])
        self.assertTrue(
            HeroDraftEvent.objects.filter(
                draft_id=pk, event_type="round_timeout"
            ).exists()
        )
        reset = self.post(data["staff_id"], f"/api/herodraft/{pk}/reset/")
        self.assertEqual(reset["configuration_revision"], 2)
        self.assertEqual(reset["draft_config"], draft["draft_config"])
        with override_settings(TEST=False):
            with self.assertRaises(ConfigurationError):
                configuration_for_new_game(Game.objects.get(pk=data["game_id"]))
        unrelated = self.scenario("supported")
        self.assertEqual(self.create(unrelated)["draft_config"]["game_type"], 1)

    @patch("tests.populate.demo.fetch_discord_avatars_for_users")
    @patch("tests.populate.demo.flush_redis_cache")
    @patch(
        "draft.services.configuration.registry.get_redis_client",
        side_effect=AssertionError(
            "offline populate must not resolve fixture bindings"
        ),
    )
    def test_demo_populates_dota_without_fixture_redis(
        self, _redis: Any, _flush: Any, _avatars: Any
    ) -> None:
        org = Organization.objects.create(name="Demo Owner")
        League.objects.create(
            name="Demo League", organization=org, steam_league_id=DTX_STEAM_LEAGUE_ID
        )
        tournament = populate_demo_herodraft_tournament(force=True)
        draft = HeroDraft.objects.get(game__tournament=tournament)
        self.assertEqual(
            draft.draft_config, get_registry().default_dota().model_dump(mode="json")
        )
