from datetime import date, time, timedelta
from typing import Any
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.catalogs.registry import get_registry
from draft.catalogs.schemas import PresetSelection
from draft.catalogs.validation import ConfigurationError
from draft.models import DraftOptions
from draft.services.configuration.registry import (
    RegistrySubject,
    bind_fixture_subject,
    unbind_fixture_subject,
)
from draft.services.configuration.resolution import configuration_for_new_game
from events.models import Event, EventRepeater, OrgEventDefaults
from events.repeater import sync_future_events
from events.serializers.events import (
    EventRepeaterSerializer,
    EventSerializer,
    OneOffEventCreateSerializer,
    OrgEventDefaultsSerializer,
)
from events.tests.base import EventTestCase
from events.tournament_sync import (
    create_tournament_for_event,
    sync_tournament_from_event,
)
from tournament.models import Game, Team
from tournament.serializers.tournament import TournamentSerializer

SELECTION = {
    "schema_version": 1,
    "preset_key": "synthetic-deadlock-16",
    "preset_version": "1",
}
DOTA_SELECTION = get_registry().current_default.model_dump(mode="json")
SUPERSEDED_DOTA_SELECTION = {
    "schema_version": 1,
    "preset_key": "dota-captains",
    "preset_version": "1",
}
DEADLOCK_SELECTION = {
    "schema_version": 1,
    "preset_key": "deadlock-16",
    "preset_version": "1",
}
PRESET_REQUIRED = "Choose a Deadlock hero-draft preset before enabling auto-create."


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class HeroDraftOwnerConfigurationTests(EventTestCase):
    def make_event(self, **fields: Any) -> Event:
        return Event.objects.create(
            organization=self.org,
            name="Configuration fixture",
            scheduled_at=timezone.now() + timedelta(days=3),
            **fields,
        )

    def bind(self, kind: str, pk: int, profile: str = "synthetic-v1") -> None:
        subject = RegistrySubject(kind=kind, pk=pk)
        bind_fixture_subject(subject, profile)
        self.addCleanup(unbind_fixture_subject, subject)

    def test_repeater_name_patch_rejects_diverged_destination_without_writes(
        self,
    ) -> None:
        repeater = EventRepeater.objects.create(
            organization=self.org,
            name="Legacy series",
            frequency="weekly",
            starts_at=date(2026, 12, 1),
            time_of_day=time(12),
            game_type=2,
            people_per_team=6,
            auto_create_hero_drafts=True,
        )
        event = self.make_event(
            event_repeater=repeater,
            game_type=2,
            people_per_team=6,
            auto_create_hero_drafts=False,
        )
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.patch(
            f"/api/events/repeaters/{repeater.pk}/", {"name": "Renamed"}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(
            response.data["hero_draft_config"][0].code, "deadlock_preset_required"
        )
        repeater.refresh_from_db()
        event.refresh_from_db()
        self.assertEqual(repeater.name, "Legacy series")
        self.assertEqual(event.name, "Configuration fixture")
        self.assertFalse(event.auto_create_hero_drafts)

    def test_event_name_patch_rejects_diverged_tournament_without_writes(self) -> None:
        event = self.make_event(
            game_type=2,
            people_per_team=6,
            auto_create_hero_drafts=True,
            hero_draft_config=SELECTION,
        )
        self.bind("event", event.pk)
        tournament = create_tournament_for_event(event)
        tournament.auto_create_hero_drafts = False
        tournament.save(update_fields=["auto_create_hero_drafts"])
        DraftOptions.objects.filter(tournament=tournament).update(
            hero_draft_config=None
        )
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.patch(
            f"/api/events/{event.pk}/", {"name": "Renamed"}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(
            response.data["hero_draft_config"][0].code, "deadlock_preset_required"
        )
        event.refresh_from_db()
        tournament.refresh_from_db()
        self.assertEqual(event.name, "Configuration fixture")
        self.assertFalse(tournament.auto_create_hero_drafts)
        self.assertIsNone(tournament.get_draft_options().hero_draft_config)

    def test_late_cascade_configuration_errors_roll_back_owner_updates(self) -> None:
        repeater = EventRepeater.objects.create(
            organization=self.org,
            name="Series",
            frequency="weekly",
            starts_at=date(2026, 12, 1),
            time_of_day=time(12),
        )
        event = self.make_event()
        client = APIClient()
        client.force_authenticate(self.admin)
        for owner, url, cascade in (
            (repeater, f"/api/events/repeaters/{repeater.pk}/", "sync_future_events"),
            (event, f"/api/events/{event.pk}/", "sync_tournament_from_event"),
        ):
            with self.subTest(cascade=cascade):
                old_name = owner.name
                with patch(
                    f"events.views.{cascade}",
                    side_effect=ConfigurationError(
                        "hero_draft_preset_unavailable", "Unavailable"
                    ),
                ):
                    response = client.patch(url, {"name": "Renamed"}, format="json")
                self.assertEqual(response.status_code, 400, response.data)
                self.assertEqual(response.data["code"], "hero_draft_preset_unavailable")
                owner.refresh_from_db()
                self.assertEqual(owner.name, old_name)

    def test_blocked_auto_create_is_field_error(self) -> None:
        event = self.make_event(game_type=2, auto_create_hero_drafts=False)
        serializer = EventSerializer(
            event, data={"auto_create_hero_drafts": True}, partial=True
        )
        self.assertFalse(serializer.is_valid())
        self.assertEqual(
            serializer.errors["hero_draft_config"][0].code,
            "deadlock_preset_required",
        )

    def test_effective_unchanged_legacy_patch_is_allowed(self) -> None:
        event = self.make_event(game_type=2, auto_create_hero_drafts=True)
        serializer = EventSerializer(
            event,
            data={"name": "Renamed", "auto_create_hero_drafts": True},
            partial=True,
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        status = EventSerializer(event).data["hero_draft_config_status"]
        self.assertEqual(status["state"], "unconfigured")
        self.assertEqual(status["code"], "deadlock_preset_required")

    def test_selection_is_validated_when_auto_create_is_off(self) -> None:
        event = self.make_event(
            game_type=2, people_per_team=6, auto_create_hero_drafts=False
        )
        self.bind("event", event.pk)
        for selection, changes, code in (
            ({**SELECTION, "sequence": []}, {}, "invalid_configuration"),
            (SELECTION, {"game_type": 1}, "hero_draft_preset_game_mismatch"),
            (SELECTION, {"people_per_team": 5}, "hero_draft_team_size_mismatch"),
        ):
            with self.subTest(code=code):
                serializer = EventSerializer(
                    event,
                    data={"hero_draft_config": selection, **changes},
                    partial=True,
                )
                self.assertFalse(serializer.is_valid())
                self.assertEqual(serializer.errors["hero_draft_config"][0].code, code)

    def test_separate_patch_get_and_unrelated_owner_are_isolated(self) -> None:
        event = self.make_event(
            game_type=2, people_per_team=6, auto_create_hero_drafts=False
        )
        self.bind("event", event.pk)
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.patch(
            f"/api/events/{event.pk}/", {"hero_draft_config": SELECTION}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        fresh = APIClient()
        fresh.force_authenticate(self.admin)
        response = fresh.get(f"/api/events/{event.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["hero_draft_config"], SELECTION)
        self.assertEqual(response.data["hero_draft_config_status"]["state"], "current")
        other = self.make_event(
            game_type=2, people_per_team=6, auto_create_hero_drafts=False
        )
        response = fresh.patch(
            f"/api/events/{other.pk}/", {"hero_draft_config": SELECTION}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.data)

    def test_defaults_and_repeater_validate_effective_configuration(self) -> None:
        defaults = OrgEventDefaults.objects.create(
            organization=self.org,
            game_type=2,
            people_per_team=6,
            auto_create_hero_drafts=False,
        )
        repeater = EventRepeater.objects.create(
            organization=self.org,
            name="Series",
            frequency="weekly",
            starts_at=date(2026, 12, 1),
            time_of_day=time(12),
            game_type=2,
            people_per_team=6,
            auto_create_hero_drafts=False,
        )
        for kind, owner, cls in (
            ("defaults", defaults, OrgEventDefaultsSerializer),
            ("repeater", repeater, EventRepeaterSerializer),
        ):
            self.bind(kind, owner.pk)
            serializer = cls(owner, data={"hero_draft_config": SELECTION}, partial=True)
            self.assertTrue(serializer.is_valid(), serializer.errors)
            serializer.save()
            self.assertEqual(
                cls(owner).data["hero_draft_config_status"]["state"], "current"
            )
        serializer = OneOffEventCreateSerializer(
            data={"scheduled_at": timezone.now() + timedelta(days=10)},
            context={"repeater": repeater},
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertNotIn("hero_draft_config", serializer.validated_data["overrides"])
        serializer = OneOffEventCreateSerializer(
            data={
                "scheduled_at": timezone.now() + timedelta(days=10),
                "hero_draft_config": None,
                "auto_create_hero_drafts": True,
            },
            context={"repeater": repeater},
        )
        self.assertFalse(serializer.is_valid())

    def test_repeater_inheritance_and_successor_preserve_stored_reference(self) -> None:
        repeater = EventRepeater.objects.create(
            organization=self.org,
            name="Series",
            frequency="weekly",
            starts_at=date(2026, 12, 1),
            time_of_day=time(12),
            game_type=2,
            people_per_team=6,
            auto_create_hero_drafts=False,
            hero_draft_config=SELECTION,
        )
        self.bind("repeater", repeater.pk, "synthetic-v2")
        event = self.make_event(
            event_repeater=repeater,
            game_type=2,
            people_per_team=6,
            auto_create_hero_drafts=False,
        )
        skipped = self.make_event(event_repeater=repeater, is_off_schedule=True)
        tournament = create_tournament_for_event(event)
        sync_future_events(repeater)
        event.refresh_from_db()
        skipped.refresh_from_db()
        self.assertEqual(event.hero_draft_config, SELECTION)
        self.assertIsNone(skipped.hero_draft_config)
        self.assertEqual(
            DraftOptions.objects.nocache().get(tournament=tournament).hero_draft_config,
            SELECTION,
        )
        data = TournamentSerializer(tournament).data["draft_options"]
        self.assertEqual(data["hero_draft_config"], SELECTION)
        self.assertEqual(data["hero_draft_config_status"]["state"], "superseded")
        self.assertEqual(
            data["hero_draft_config_status"]["resolved_preset_version"], "2"
        )

    def test_tournament_nested_options_validate_against_owner(self) -> None:
        event = self.make_event(
            game_type=2, people_per_team=6, auto_create_hero_drafts=False
        )
        self.bind("event", event.pk)
        tournament = create_tournament_for_event(event)
        serializer = TournamentSerializer(
            tournament,
            data={"draft_options": {"hero_draft_config": SELECTION}},
            partial=True,
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(
            serializer.validated_data["draft_options"]["hero_draft_config"], SELECTION
        )
        serializer = TournamentSerializer(
            tournament, data={"auto_create_hero_drafts": True}, partial=True
        )
        self.assertFalse(serializer.is_valid())

    def test_tournament_sync_validates_destination_before_writes(self) -> None:
        event = self.make_event(
            game_type=2, people_per_team=6, auto_create_hero_drafts=False
        )
        tournament = create_tournament_for_event(event)
        opts = tournament.get_draft_options()
        opts.hero_draft_config = SELECTION
        opts.save()
        event.name = "Changed"
        event.auto_create_hero_drafts = True
        with self.assertRaises(ConfigurationError) as raised:
            sync_tournament_from_event(event)
        self.assertEqual(raised.exception.code, "hero_draft_preset_unknown")
        tournament.refresh_from_db()
        self.assertFalse(tournament.auto_create_hero_drafts)

    def test_status_withdrawn_and_invalid_do_not_break_reads(self) -> None:
        event = self.make_event(
            game_type=2, people_per_team=6, hero_draft_config=SELECTION
        )
        self.bind("event", event.pk, "synthetic-withdrawn")
        self.assertEqual(
            EventSerializer(event).data["hero_draft_config_status"]["state"], "stale"
        )
        event.hero_draft_config = {"sequence": []}
        self.assertEqual(
            EventSerializer(event).data["hero_draft_config_status"]["state"], "invalid"
        )

    def test_order_key_and_superseded_writes_are_rejected(self) -> None:
        event = self.make_event(game_type=2, people_per_team=6)
        order_key = {**SELECTION, "preset_key": "deadlock-order-16"}
        serializer = EventSerializer(
            event, data={"hero_draft_config": order_key}, partial=True
        )
        self.assertFalse(serializer.is_valid())
        self.assertEqual(
            serializer.errors["hero_draft_config"][0].code,
            "hero_draft_preset_unknown",
        )
        self.bind("event", event.pk, "synthetic-v2")
        serializer = EventSerializer(
            event, data={"hero_draft_config": SELECTION}, partial=True
        )
        self.assertFalse(serializer.is_valid())
        self.assertEqual(
            serializer.errors["hero_draft_config"][0].code,
            "hero_draft_preset_superseded",
        )

    def test_event_patch_validates_future_tournament_destination(self) -> None:
        event = self.make_event(game_type=2, people_per_team=6)
        self.bind("event", event.pk)
        tournament = create_tournament_for_event(event)
        options = tournament.get_draft_options()
        options.hero_draft_config = SELECTION
        options.save()
        serializer = EventSerializer(event, data={"people_per_team": 5}, partial=True)
        self.assertFalse(serializer.is_valid())
        self.assertEqual(
            serializer.errors["hero_draft_config"][0].code,
            "hero_draft_team_size_mismatch",
        )

    def test_bound_owner_is_production_only_outside_test_settings(self) -> None:
        event = self.make_event(game_type=2, people_per_team=6)
        self.bind("event", event.pk)
        with override_settings(TEST=False):
            serializer = EventSerializer(
                event, data={"hero_draft_config": SELECTION}, partial=True
            )
            self.assertFalse(serializer.is_valid())
            self.assertEqual(
                serializer.errors["hero_draft_config"][0].code,
                "hero_draft_preset_unknown",
            )

    def test_tournament_sync_rolls_back_late_option_failure(self) -> None:
        event = self.make_event()
        tournament = create_tournament_for_event(event)
        old_name = tournament.name
        event.tournament_name = "Must roll back"
        with patch(
            "events.tournament_sync.apply_event_draft_options",
            side_effect=RuntimeError("late failure"),
        ):
            with self.assertRaisesRegex(RuntimeError, "late failure"):
                sync_tournament_from_event(event)
        tournament.refresh_from_db()
        self.assertEqual(tournament.name, old_name)

    def test_cascade_validates_all_destinations_before_first_write(self) -> None:
        repeater = EventRepeater.objects.create(
            organization=self.org,
            name="New series name",
            frequency="weekly",
            starts_at=date(2026, 12, 1),
            time_of_day=time(12),
            game_type=2,
            people_per_team=6,
            hero_draft_config=SELECTION,
        )
        self.bind("repeater", repeater.pk)
        first = self.make_event(event_repeater=repeater)
        invalid = self.make_event(event_repeater=repeater)
        self.bind("event", invalid.pk, "synthetic-withdrawn")
        with self.assertRaises(ConfigurationError) as raised:
            sync_future_events(repeater)
        self.assertEqual(raised.exception.code, "hero_draft_preset_stale")
        first.refresh_from_db()
        self.assertEqual(first.name, "Configuration fixture")
        self.assertIsNone(first.hero_draft_config)

    def test_null_clears_and_read_only_status_cannot_be_forged(self) -> None:
        event = self.make_event(
            game_type=2, people_per_team=6, hero_draft_config=SELECTION
        )
        self.bind("event", event.pk)
        serializer = EventSerializer(
            event,
            data={
                "hero_draft_config": None,
                "hero_draft_config_status": {"state": "current"},
            },
            partial=True,
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        event.refresh_from_db()
        self.assertIsNone(event.hero_draft_config)
        self.assertEqual(
            EventSerializer(event).data["hero_draft_config_status"]["state"],
            "unconfigured",
        )

    def test_status_reports_invalid_team_size(self) -> None:
        event = self.make_event(
            game_type=2, people_per_team=5, hero_draft_config=SELECTION
        )
        self.bind("event", event.pk)
        status = EventSerializer(event).data["hero_draft_config_status"]
        self.assertEqual(status["state"], "invalid")
        self.assertEqual(status["code"], "hero_draft_team_size_mismatch")

    def test_reactivate_rolls_back_when_destination_configuration_fails(
        self,
    ) -> None:
        repeater = EventRepeater.objects.create(
            organization=self.org,
            name="Paused legacy series",
            frequency="weekly",
            starts_at=date(2026, 12, 1),
            time_of_day=time(12),
            game_type=2,
            people_per_team=6,
            auto_create_hero_drafts=True,
            is_active=False,
        )
        self.make_event(
            event_repeater=repeater,
            game_type=2,
            people_per_team=6,
            auto_create_hero_drafts=False,
        )
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.post(f"/api/events/repeaters/{repeater.pk}/reactivate/")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data["code"], "deadlock_preset_required")
        repeater.refresh_from_db()
        self.assertFalse(repeater.is_active)

    def _defaults_with_selection(self) -> OrgEventDefaults:
        defaults = OrgEventDefaults.objects.create(
            organization=self.org,
            game_type=2,
            people_per_team=6,
            auto_create_hero_drafts=False,
            hero_draft_config=SELECTION,
        )
        self.bind("defaults", defaults.pk)
        return defaults

    def test_new_event_and_repeater_inherit_org_default_selection(self) -> None:
        self._defaults_with_selection()
        event_serializer = EventSerializer(
            data={
                "organization": self.org.pk,
                "name": "Inherits defaults",
                "scheduled_at": timezone.now() + timedelta(days=5),
                "game_type": 2,
                "people_per_team": 6,
                "auto_create_hero_drafts": False,
            }
        )
        self.assertTrue(event_serializer.is_valid(), event_serializer.errors)
        self.assertEqual(event_serializer.save().hero_draft_config, SELECTION)
        repeater_serializer = EventRepeaterSerializer(
            data={
                "organization": self.org.pk,
                "name": "Inherits defaults",
                "frequency": "weekly",
                "starts_at": "2026-12-01",
                "time_of_day": "12:00",
                "game_type": 2,
                "people_per_team": 6,
                "auto_create_hero_drafts": False,
            }
        )
        self.assertTrue(repeater_serializer.is_valid(), repeater_serializer.errors)
        self.assertEqual(repeater_serializer.save().hero_draft_config, SELECTION)

    def test_org_default_selection_skips_other_games_and_explicit_values(
        self,
    ) -> None:
        self._defaults_with_selection()
        base = {
            "organization": self.org.pk,
            "name": "Own selection",
            "scheduled_at": timezone.now() + timedelta(days=5),
            "auto_create_hero_drafts": False,
        }
        for extra in (
            {"game_type": 1},
            {"game_type": 2, "people_per_team": 6, "hero_draft_config": None},
        ):
            serializer = EventSerializer(data={**base, **extra})
            self.assertTrue(serializer.is_valid(), serializer.errors)
            self.assertIsNone(serializer.save().hero_draft_config)

    def test_org_default_selection_is_validated_for_the_new_event(self) -> None:
        self._defaults_with_selection()
        serializer = EventSerializer(
            data={
                "organization": self.org.pk,
                "name": "Wrong team size",
                "scheduled_at": timezone.now() + timedelta(days=5),
                "game_type": 2,
                "people_per_team": 5,
                "auto_create_hero_drafts": False,
            }
        )
        self.assertFalse(serializer.is_valid())
        self.assertEqual(
            serializer.errors["hero_draft_config"][0].code,
            "hero_draft_team_size_mismatch",
        )

    def _owner_urls(self) -> list[tuple[str, str]]:
        event = self.make_event(
            game_type=2,
            people_per_team=6,
            auto_create_hero_drafts=False,
            hero_draft_config=SELECTION,
        )
        self.bind("event", event.pk)
        defaults = self._defaults_with_selection()
        return [
            ("event", f"/api/events/{event.pk}/"),
            ("defaults", f"/api/events/defaults/{defaults.pk}/"),
        ]

    def test_null_deadlock_selection_saves_with_auto_create_off(self) -> None:
        client = APIClient()
        client.force_authenticate(self.admin)
        for kind, url in self._owner_urls():
            with self.subTest(owner=kind):
                response = client.patch(
                    url,
                    {"hero_draft_config": None, "auto_create_hero_drafts": False},
                    format="json",
                )
                self.assertEqual(response.status_code, 200, response.data)
                self.assertIsNone(response.data["hero_draft_config"])
                self.assertEqual(
                    response.data["hero_draft_config_status"]["code"],
                    "deadlock_preset_required",
                )

    def test_null_deadlock_selection_with_auto_create_on_requires_preset(
        self,
    ) -> None:
        client = APIClient()
        client.force_authenticate(self.admin)
        for kind, url in self._owner_urls():
            with self.subTest(owner=kind):
                response = client.patch(
                    url,
                    {"hero_draft_config": None, "auto_create_hero_drafts": True},
                    format="json",
                )
                self.assertEqual(response.status_code, 400, response.data)
                self.assertEqual(
                    response.data["hero_draft_config"][0].code,
                    "deadlock_preset_required",
                )
                self.assertEqual(
                    response.json(), {"hero_draft_config": [PRESET_REQUIRED]}
                )

    def _post_dota_event(
        self, default: dict[str, Any] = DOTA_SELECTION, **body: Any
    ) -> dict[str, Any]:
        OrgEventDefaults.objects.create(
            organization=self.org, game_type=1, hero_draft_config=default
        )
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.post(
            "/api/events/",
            {
                "organization": self.org.pk,
                "name": "Dota inheritance",
                "scheduled_at": (timezone.now() + timedelta(days=5)).isoformat(),
                "game_type": 1,
                **body,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def test_event_create_without_key_inherits_org_default(self) -> None:
        data = self._post_dota_event()
        self.assertEqual(data["hero_draft_config"], DOTA_SELECTION)
        self.assertEqual(
            Event.objects.get(pk=data["id"]).hero_draft_config, DOTA_SELECTION
        )

    def test_event_create_upgrades_superseded_org_default(self) -> None:
        self.assertNotEqual(SUPERSEDED_DOTA_SELECTION, DOTA_SELECTION)
        data = self._post_dota_event(default=SUPERSEDED_DOTA_SELECTION)
        self.assertEqual(data["hero_draft_config"], DOTA_SELECTION)
        self.assertEqual(data["hero_draft_config_status"]["state"], "current")

    def test_event_create_rejects_explicit_superseded_selection(self) -> None:
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.post(
            "/api/events/",
            {
                "organization": self.org.pk,
                "name": "Explicit superseded",
                "scheduled_at": (timezone.now() + timedelta(days=5)).isoformat(),
                "game_type": 1,
                "hero_draft_config": SUPERSEDED_DOTA_SELECTION,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(
            response.data["hero_draft_config"][0].code,
            "hero_draft_preset_superseded",
        )

    def test_event_create_with_explicit_null_does_not_inherit(self) -> None:
        data = self._post_dota_event(hero_draft_config=None)
        self.assertIsNone(data["hero_draft_config"])
        self.assertIsNone(Event.objects.get(pk=data["id"]).hero_draft_config)

    def test_real_deadlock_preset_propagates_to_tournament_and_game(self) -> None:
        event = self.make_event(game_type=2, people_per_team=6)
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.patch(
            f"/api/events/{event.pk}/",
            {"hero_draft_config": DEADLOCK_SELECTION, "auto_create_hero_drafts": True},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["hero_draft_config"], DEADLOCK_SELECTION)
        self.assertEqual(response.data["hero_draft_config_status"]["state"], "current")
        event.refresh_from_db()
        tournament = create_tournament_for_event(event)
        self.assertTrue(tournament.auto_create_hero_drafts)
        self.assertEqual(
            tournament.get_draft_options(fresh=True).hero_draft_config,
            DEADLOCK_SELECTION,
        )
        captains = [
            CustomUser.objects.create_user(username=f"dl_propagate_{i}")
            for i in range(2)
        ]
        teams = [
            Team.objects.create(tournament=tournament, name=f"DL {i}", captain=cap)
            for i, cap in enumerate(captains)
        ]
        game = Game.objects.create(
            tournament=tournament, radiant_team=teams[0], dire_team=teams[1]
        )
        self.assertEqual(
            configuration_for_new_game(game),
            get_registry().resolve(PresetSelection.model_validate(DEADLOCK_SELECTION)),
        )

    def test_team_size_mismatch_rejected_on_event(self) -> None:
        event = self.make_event(game_type=2, people_per_team=5)
        client = APIClient()
        client.force_authenticate(self.admin)
        response = client.patch(
            f"/api/events/{event.pk}/",
            {"hero_draft_config": DEADLOCK_SELECTION},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(
            response.data["hero_draft_config"][0].code,
            "hero_draft_team_size_mismatch",
        )
        errors = response.json()["hero_draft_config"]
        self.assertIsInstance(errors, list)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], str)
        event.refresh_from_db()
        self.assertIsNone(event.hero_draft_config)
