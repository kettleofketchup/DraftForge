from concurrent.futures import ThreadPoolExecutor
from contextvars import Context
from datetime import date, time
from unittest.mock import patch

from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.utils import timezone
from redis.exceptions import ConnectionError as RedisConnectionError

from common.redis_client import get_redis_client
from draft.catalogs.fixture_profiles import SYNTHETIC_SEQUENCES
from draft.catalogs.registry import get_registry
from draft.catalogs.schemas import PresetSelection
from draft.catalogs.validation import ConfigurationError
from draft.models import HeroDraft
from draft.services.configuration.registry import (
    RegistrySubject,
    bind_fixture_subject,
    fixture_binding_key,
    registry_for_subject,
    unbind_fixture_subject,
)
from events.models import Event, EventRepeater, OrgEventDefaults
from org.models import Organization
from tournament.models import Game, Tournament


@override_settings(TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test")
class FixtureRegistryTests(TransactionTestCase):
    def setUp(self) -> None:
        self.organization = Organization.objects.create(
            name="Registry fixture isolation"
        )
        self.repeater = EventRepeater.objects.create(
            organization=self.organization,
            name="Fixture root",
            frequency="weekly",
            time_of_day=time(12),
            starts_at=date(2026, 12, 1),
        )
        self.tournament = Tournament.objects.create(
            name="Registry fixture", date_played=timezone.now()
        )
        self.event = Event.objects.create(
            organization=self.organization,
            event_repeater=self.repeater,
            tournament=self.tournament,
            name="Fixture event",
            scheduled_at=timezone.now(),
        )
        self.game = Game.objects.create(tournament=self.tournament)
        self.draft = HeroDraft.objects.create(game=self.game)
        self.subject = RegistrySubject(kind="repeater", pk=self.repeater.pk)
        self.bound: list[RegistrySubject] = []
        self.selection = PresetSelection(
            preset_key="synthetic-deadlock-16", preset_version="1"
        )

    def tearDown(self) -> None:
        for subject in self.bound:
            unbind_fixture_subject(subject)
        super().tearDown()

    def bind(self, subject: RegistrySubject, profile: str = "synthetic-v1") -> None:
        bind_fixture_subject(subject, profile)
        self.bound.append(subject)

    def version(self, subject: RegistrySubject | None) -> str:
        return (
            registry_for_subject(subject)
            .resolve(self.selection)
            .sequence_source.version
        )

    def test_persisted_ancestry_survives_fresh_context_and_thread(self) -> None:
        self.bind(self.subject)
        for subject in (
            self.subject,
            RegistrySubject(kind="event", pk=self.event.pk),
            RegistrySubject(kind="tournament", pk=self.tournament.pk),
            RegistrySubject(kind="game", pk=self.game.pk),
            RegistrySubject(kind="draft", pk=self.draft.pk),
        ):
            with self.subTest(subject=subject):
                self.assertEqual(Context().run(self.version, subject), "1")
                with ThreadPoolExecutor(max_workers=1) as executor:
                    self.assertEqual(
                        executor.submit(Context().run, self.version, subject).result(),
                        "1",
                    )
        descendant = Game.objects.create(tournament=self.tournament)
        self.assertEqual(
            self.version(RegistrySubject(kind="game", pk=descendant.pk)), "1"
        )

    def test_nearest_binding_isolated_from_other_records_and_defaults(self) -> None:
        self.bind(self.subject)
        game_subject = RegistrySubject(kind="game", pk=self.game.pk)
        self.bind(game_subject, "synthetic-v2")
        self.assertEqual(self.version(game_subject), "2")
        self.assertEqual(
            self.version(RegistrySubject(kind="draft", pk=self.draft.pk)), "2"
        )
        self.assertEqual(self.version(self.subject), "1")
        unbind_fixture_subject(game_subject)
        self.assertEqual(self.version(game_subject), "1")
        defaults = OrgEventDefaults.objects.create(organization=self.organization)
        defaults_subject = RegistrySubject(kind="defaults", pk=defaults.pk)
        self.bind(defaults_subject, "synthetic-v2")
        unrelated = Event.objects.create(
            organization=self.organization,
            name="Unrelated",
            scheduled_at=timezone.now(),
        )
        for subject in (
            None,
            RegistrySubject(kind="event", pk=unrelated.pk),
            RegistrySubject(kind="draft", pk=999999),
        ):
            with self.subTest(subject=subject), self.assertRaises(ConfigurationError):
                self.version(subject)
        self.assertEqual(self.version(defaults_subject), "2")
        self.assertFalse(
            [p for p in get_registry().options(2).presets if "synthetic" in p.key]
        )

    def test_distinct_profiles_do_not_interfere_in_threads(self) -> None:
        self.bind(self.subject)
        other = Tournament.objects.create(
            name="Other fixture", date_played=timezone.now()
        )
        other_subject = RegistrySubject(kind="tournament", pk=other.pk)
        self.bind(other_subject, "synthetic-v2")
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(self.version, subject)
                for subject in (self.subject, other_subject)
            ]
            self.assertEqual([future.result() for future in futures], ["1", "2"])

    def test_expired_and_invalid_bindings_fail_closed(self) -> None:
        self.bind(self.subject)
        client = get_redis_client()
        key = fixture_binding_key(self.subject)
        self.assertGreater(client.ttl(key), 0)
        self.assertLessEqual(client.ttl(key), 86400)
        client.pexpire(key, 0)
        with self.assertRaises(ConfigurationError):
            self.version(self.subject)
        self.assertEqual(
            registry_for_subject(self.subject).default_dota().catalog_version, "2"
        )
        client.set(key, "unrecognized-profile", ex=60)
        with self.assertRaises(ConfigurationError) as caught:
            registry_for_subject(RegistrySubject(kind="draft", pk=self.draft.pk))
        self.assertEqual(caught.exception.code, "fixture_binding_invalid")

    def test_unknown_profiles_missing_subjects_and_invalid_leases_rejected(
        self,
    ) -> None:
        for profile, ttl in (
            ("unknown", 60),
            ("synthetic-v1", 0),
            ("synthetic-v1", 86401),
            ("synthetic-v1", True),
        ):
            with (
                self.subTest(profile=profile, ttl=ttl),
                self.assertRaises(ConfigurationError),
            ):
                bind_fixture_subject(self.subject, profile, ttl_seconds=ttl)
        with self.assertRaises(ConfigurationError):
            bind_fixture_subject(
                RegistrySubject(kind="event", pk=999999), "synthetic-v1"
            )
        for pk in (True, "1", 0, -1):
            with self.assertRaises((ValueError, TypeError)):
                RegistrySubject(kind="event", pk=pk)

    def test_missing_tournament_cannot_be_bound(self) -> None:
        subject = RegistrySubject(kind="tournament", pk=999999)
        self.bound.append(subject)
        with self.assertRaises(ConfigurationError):
            bind_fixture_subject(subject, "synthetic-v1")

    def test_binding_keys_are_scoped_to_the_stack_and_test_run(self) -> None:
        self.bind(self.subject)
        with override_settings(REDIS_KEY_SCOPE="another-stack:"):
            with self.assertRaises(ConfigurationError):
                self.version(self.subject)
        with override_settings(REDIS_KEY_NAMESPACE="another-test-run:"):
            with self.assertRaises(ConfigurationError):
                self.version(self.subject)
        self.assertEqual(self.version(self.subject), "1")

    def test_missing_or_ambiguous_ancestry_cannot_inherit(self) -> None:
        self.bind(self.subject)
        Event.objects.create(
            organization=self.organization,
            tournament=self.tournament,
            name="Ambiguous source",
            scheduled_at=timezone.now(),
        )
        with self.assertRaises(ConfigurationError):
            self.version(RegistrySubject(kind="game", pk=self.game.pk))
        self.draft.delete()
        with self.assertRaises(ConfigurationError):
            self.version(RegistrySubject(kind="draft", pk=self.draft.pk or 999999))

    def test_non_test_or_release_settings_never_read_fixture_bindings(self) -> None:
        self.bind(self.subject)
        for changes in (
            {"TEST": False},
            {"RELEASE": True},
            {"DEBUG": False},
            {"NODE_ENV": "prod"},
            {"NODE_ENV": "release"},
        ):
            with self.subTest(changes=changes), override_settings(**changes):
                with patch(
                    "draft.services.configuration.registry.get_redis_client",
                    side_effect=AssertionError("Redis must not be consulted"),
                ):
                    self.assertIs(registry_for_subject(self.subject), get_registry())
                    self.assertFalse(
                        [
                            p
                            for p in registry_for_subject(self.subject)
                            .options(2)
                            .presets
                            if "synthetic" in p.key
                        ]
                    )
                    self.assertEqual(
                        registry_for_subject(self.subject).default_dota().catalog_key,
                        "dota",
                    )
                    with self.assertRaises(ConfigurationError):
                        bind_fixture_subject(self.subject, "synthetic-v1")

    def test_redis_failure_is_a_typed_failure_not_dota_fallback(self) -> None:
        with patch(
            "draft.services.configuration.registry.get_redis_client",
            side_effect=RedisConnectionError("unavailable"),
        ):
            with self.assertRaises(ConfigurationError) as caught:
                registry_for_subject(self.subject)
        self.assertEqual(caught.exception.code, "fixture_registry_unavailable")
        self.assertEqual(registry_for_subject(None).default_dota().catalog_key, "dota")


class SyntheticSequenceTests(SimpleTestCase):
    def test_synthetic_sequences_match_candidate_orders(self) -> None:
        registry = get_registry()
        orders = {o.key: o for o in registry.orders} | {
            c.order.key: c.order for c in registry.candidates
        }
        self.assertEqual(
            set(SYNTHETIC_SEQUENCES), {"synthetic-deadlock-16", "synthetic-deadlock-18"}
        )
        for count in ("16", "18"):
            with self.subTest(count=count):
                self.assertEqual(
                    SYNTHETIC_SEQUENCES[f"synthetic-deadlock-{count}"],
                    orders[f"deadlock-order-{count}"].sequence,
                )
