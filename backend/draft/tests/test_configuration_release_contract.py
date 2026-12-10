import importlib
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIRequestFactory

from draft.catalogs import registry as registry_module
from draft.catalogs.export_archive import archive, bundle
from draft.catalogs.fixture_profiles import FIXTURE_PROFILES, synthetic_registry
from draft.catalogs.registry import (
    DOTA_GAME_TYPE,
    CatalogRegistry,
    get_registry,
    load_archive,
)
from draft.catalogs.schemas import CatalogRecord, HeroRecord, PresetSelection
from draft.catalogs.validation import (
    ConfigurationError,
    canonical_digest,
    validate_snapshot,
)
from draft.services.configuration.registry import (
    RegistrySubject,
    bind_fixture_subject,
    fixture_bindings_enabled,
    registry_for_subject,
    unbind_fixture_subject,
)
from org.models import Organization
from tests.herodraft_configuration_scenarios import configuration_scenario

DEADLOCK_GAME_TYPE = 2
GATED_BLOCKERS = frozenset(
    {
        "deadlock_catalog_unverified",
        "deadlock_eligibility_unverified",
        "deadlock_asset_terms_unverified",
        "deadlock_top_event_coverage_incomplete",
    }
)
RELEASE_LIKE_SETTINGS: tuple[dict[str, Any], ...] = (
    {"TEST": False},
    {"RELEASE": True},
    {"DEBUG": False},
    {"NODE_ENV": "prod"},
    {"NODE_ENV": "release"},
    {"TEST": False, "RELEASE": True, "DEBUG": False, "NODE_ENV": "release"},
)
TEST_SETTINGS: dict[str, Any] = {
    "TEST": True,
    "DEBUG": True,
    "RELEASE": False,
    "NODE_ENV": "test",
}
SUBJECTS = tuple(
    RegistrySubject(kind=kind, pk=1)
    for kind in ("defaults", "repeater", "event", "tournament", "game", "draft")
)
FROZEN_DOTA_V1: dict[str, Any] = importlib.import_module(
    "draft.migrations.0004_hero_draft_configuration"
).FROZEN_DOTA_V1


def _no_redis(*_: object, **__: object) -> None:
    raise AssertionError("Release settings must not consult fixture bindings.")


def _synthetic_snapshots() -> list[dict[str, Any]]:
    snapshots: list[dict[str, Any]] = []
    for profile in sorted(FIXTURE_PROFILES):
        fixture = synthetic_registry(profile)
        for game_type in (DOTA_GAME_TYPE, DEADLOCK_GAME_TYPE):
            _, configurations = fixture.archive(game_type)
            for snapshot in configurations:
                raw = snapshot.model_dump(mode="json")
                if raw not in snapshots:
                    snapshots.append(raw)
    return snapshots


def _production_only(raw: dict[str, Any]) -> bool:
    try:
        validate_snapshot(raw)
    except ConfigurationError:
        return False
    return True


def assert_release_contract(registry: CatalogRegistry) -> None:
    """Gated (all blockers open, no Deadlock presets) or fully evidenced."""
    options = registry.options(DEADLOCK_GAME_TYPE)
    codes = {b.code for b in options.blockers}
    deadlock_presets = [
        p
        for p in registry.presets
        if any(
            c.game_type == DEADLOCK_GAME_TYPE
            and (c.key, c.version) == (p.catalog_key, p.catalog_version)
            for c in registry.catalogs
        )
    ]
    if codes:
        if not GATED_BLOCKERS <= codes:
            raise AssertionError(f"Partially closed gate: open {sorted(codes)}.")
        if deadlock_presets or options.presets or options.availability != "unavailable":
            raise AssertionError("Gated Deadlock must expose no executable preset.")
        return
    if not deadlock_presets or options.availability != "supported":
        raise AssertionError("Closed gates require supported Deadlock presets.")
    for preset in deadlock_presets:
        catalog = next(
            c
            for c in registry.catalogs
            if (c.key, c.version) == (preset.catalog_key, preset.catalog_version)
        )
        if not (
            catalog.catalog_verified
            and catalog.eligibility_verified
            and catalog.terms_verified
            and catalog.source_url.startswith("https://")
        ):
            raise AssertionError(f"Catalog {catalog.key} lacks release evidence.")
        sources = [s for s in registry.provenance if s.id in preset.provenance_ids]
        if len(sources) != len(preset.provenance_ids):
            raise AssertionError(f"Preset {preset.key} provenance is missing.")
        for source in sources:
            if not (
                source.verified
                and source.source_digest is not None
                and source.source_url.startswith("https://")
                and source.retrieved_at
            ):
                raise AssertionError(f"Provenance {source.id} is not durable.")


class ProductionReleaseContractTests(SimpleTestCase):
    def test_production_registry_satisfies_the_release_contract(self) -> None:
        assert_release_contract(get_registry())

    def test_gated_state_has_no_deadlock_presets_and_all_four_blockers(self) -> None:
        registry = get_registry()
        options = registry.options(DEADLOCK_GAME_TYPE)
        if options.availability == "supported":
            self.skipTest("Evidenced supported state is checked by the contract.")
        self.assertEqual({b.code for b in options.blockers}, GATED_BLOCKERS)
        self.assertEqual(options.presets, ())
        self.assertEqual(options.catalogs, ())
        self.assertEqual(registry.archive(DEADLOCK_GAME_TYPE), ((), ()))

    def test_synthetic_registries_cannot_pass_the_release_contract(self) -> None:
        for profile in sorted(FIXTURE_PROFILES):
            with self.subTest(profile=profile), self.assertRaises(AssertionError):
                assert_release_contract(synthetic_registry(profile))

    def test_production_metadata_never_exposes_candidates_or_fixtures(self) -> None:
        registry = get_registry()
        hidden = {c.order.key for c in registry.candidates} | {
            s.id for c in registry.candidates for s in c.provenance
        }
        for profile in sorted(FIXTURE_PROFILES):
            fixture = synthetic_registry(profile)
            hidden |= {p.key for p in fixture.presets} - {
                p.key for p in registry.presets
            }
            hidden |= {c.key for c in fixture.catalogs} - {
                c.key for c in registry.catalogs
            }
        self.assertTrue(hidden)
        published = [
            registry.options(DOTA_GAME_TYPE).model_dump_json(),
            registry.options(DEADLOCK_GAME_TYPE).model_dump_json(),
            json.dumps(bundle()),
        ]
        for payload in published:
            for marker in sorted(hidden) + ["fixture:", "synthetic"]:
                with self.subTest(marker=marker):
                    self.assertNotIn(marker, payload)
        for game_type in (DOTA_GAME_TYPE, DEADLOCK_GAME_TYPE):
            for selection in (
                PresetSelection(preset_key=key, preset_version="1")
                for key in sorted(hidden)
                if key.startswith(("synthetic-deadlock-", "deadlock-order-"))
            ):
                with (
                    self.subTest(game_type=game_type, selection=selection),
                    self.assertRaises(ConfigurationError) as caught,
                ):
                    registry.resolve(selection)
                self.assertIn(
                    caught.exception.code,
                    {"hero_draft_preset_unknown", "hero_draft_preset_unavailable"},
                )

    def test_current_default_and_active_presets_recognize_archived_snapshots(
        self,
    ) -> None:
        registry = get_registry()
        archived = [
            snapshot
            for game_type in (DOTA_GAME_TYPE, DEADLOCK_GAME_TYPE)
            for snapshot in registry.archive(game_type)[1]
        ]
        self.assertIn(registry.default_dota(), archived)
        for snapshot in archived:
            with self.subTest(source=snapshot.sequence_source):
                self.assertEqual(registry.recognize(snapshot), snapshot)
                self.assertEqual(
                    validate_snapshot(snapshot.model_dump(mode="json")), snapshot
                )
        for preset in (p for p in registry.presets if p.active):
            with self.subTest(preset=preset.key):
                resolved = registry.resolve(
                    PresetSelection(
                        preset_key=preset.key, preset_version=preset.version
                    )
                )
                self.assertIn(resolved, archived)
        offered = {
            (p.key, p.version)
            for game_type in (DOTA_GAME_TYPE, DEADLOCK_GAME_TYPE)
            for p in registry.options(game_type).presets
        }
        self.assertEqual(
            offered, {(p.key, p.version) for p in registry.presets if p.active}
        )
        self.assertEqual(
            registry.options(DOTA_GAME_TYPE).current_default, registry.current_default
        )
        self.assertEqual(archive(registry).current_default, registry.current_default)

    def test_historical_dota_backfill_identity_remains_covered(self) -> None:
        registry = get_registry()
        frozen = validate_snapshot(FROZEN_DOTA_V1)
        self.assertEqual(registry.recognize(frozen), frozen)
        published = archive(registry)
        self.assertIn(frozen, published.configurations)
        for snapshot in published.configurations:
            slugs = {
                hero.id: hero.slug
                for catalog in published.catalogs
                if (catalog.key, catalog.version)
                == (snapshot.catalog_key, snapshot.catalog_version)
                for hero in catalog.heroes
            }
            with self.subTest(version=snapshot.catalog_version):
                self.assertTrue(set(snapshot.eligible_hero_ids) <= slugs.keys())


class ReleaseSettingsFixtureIsolationTests(SimpleTestCase):
    def test_release_settings_never_read_bindings_or_recognize_synthetics(
        self,
    ) -> None:
        synthetic = [raw for raw in _synthetic_snapshots() if not _production_only(raw)]
        self.assertTrue(synthetic)
        for changes in RELEASE_LIKE_SETTINGS:
            with (
                self.subTest(settings=changes),
                override_settings(**{**TEST_SETTINGS, **changes}),
                patch(
                    "draft.services.configuration.registry.get_redis_client",
                    side_effect=_no_redis,
                ),
            ):
                self.assertFalse(fixture_bindings_enabled())
                for subject in SUBJECTS:
                    registry = registry_for_subject(subject)
                    self.assertIs(registry, get_registry())
                    for raw in synthetic:
                        with self.assertRaises(ConfigurationError) as caught:
                            validate_snapshot(raw, registry=registry)
                        self.assertEqual(caught.exception.code, "unknown_configuration")
                with self.assertRaises(ConfigurationError) as caught:
                    bind_fixture_subject(SUBJECTS[0], "synthetic-v1")
                self.assertEqual(caught.exception.code, "fixture_registry_disabled")
                unbind_fixture_subject(SUBJECTS[0])

    def test_shipped_settings_flags_cannot_enable_bindings_in_release(self) -> None:
        with override_settings(**{**TEST_SETTINGS, "RELEASE": True}):
            self.assertFalse(fixture_bindings_enabled())
        with override_settings(**TEST_SETTINGS):
            self.assertTrue(fixture_bindings_enabled())


class ReleaseSettingsScenarioEndpointTests(TestCase):
    def test_scenario_setup_is_not_found_and_writes_nothing(self) -> None:
        factory = APIRequestFactory()
        before = Organization.objects.count()
        for changes in RELEASE_LIKE_SETTINGS:
            for method in ("post", "delete"):
                with (
                    self.subTest(settings=changes, method=method),
                    override_settings(**{**TEST_SETTINGS, **changes}),
                    patch(
                        "draft.services.configuration.registry.get_redis_client",
                        side_effect=_no_redis,
                    ),
                ):
                    request = getattr(factory, method)(
                        "/api/tests/herodraft-configuration/scenario/",
                        {"kind": "deadlock_collision"},
                        format="json",
                    )
                    self.assertEqual(configuration_scenario(request).status_code, 404)
        self.assertEqual(Organization.objects.count(), before)


def _write_manifest(data: Path, mutate: dict[str, Any]) -> None:
    orders = json.loads((data / "orders.json").read_text())
    candidates = json.loads((data / "candidates.json").read_text())
    blockers = json.loads((data / "blockers.json").read_text())
    candidate = next(c for c in candidates if len(c["order"]["sequence"]) == 16)
    heroes = tuple(
        HeroRecord(id=i, slug=f"gate-hero-{i}", name=f"Gate hero {i}")
        for i in range(1, 17)
    )
    catalog = CatalogRecord(
        key="deadlock",
        version="1",
        game_type=DEADLOCK_GAME_TYPE,
        digest=canonical_digest([h.model_dump(mode="json") for h in heroes]),
        build="Temporary gate fixture; not game data",
        source_url="https://gate.invalid/catalog",
        retrieved_at="2026-12-01",
        source_digest="0" * 64,
        eligibility_policy="Temporary gate fixture.",
        data_terms="Temporary gate fixture.",
        asset_terms="Temporary gate fixture.",
        catalog_verified=True,
        eligibility_verified=True,
        terms_verified=True,
        heroes=heroes,
    ).model_dump(mode="json")
    sources = [
        {**s, "verified": True, "source_digest": s["source_digest"] or "1" * 64}
        for s in candidate["provenance"]
    ]
    for field, value in mutate.get("catalog", {}).items():
        catalog[field] = value
    if mutate.get("provenance_unverified"):
        sources = candidate["provenance"]
    orders["orders"].append(candidate["order"])
    orders["provenance"].extend(sources)
    orders["presets"].append(
        {
            "key": "gate-deadlock",
            "version": "1",
            "catalog_key": "deadlock",
            "catalog_version": "1",
            "order_key": candidate["order"]["key"],
            "order_version": candidate["order"]["version"],
            "eligible_hero_ids": list(range(1, 17)),
            "provenance_ids": [s["id"] for s in sources],
            "side_labels": ["First slot", "Second slot"],
        }
    )
    if not mutate.get("keep_candidate"):
        candidates = [c for c in candidates if c is not candidate]
    if not mutate.get("keep_blockers"):
        blockers = [b for b in blockers if b["game_type"] != DEADLOCK_GAME_TYPE]
    (data / "deadlock-v1.json").write_text(json.dumps(catalog))
    (data / "orders.json").write_text(json.dumps(orders))
    (data / "candidates.json").write_text(json.dumps(candidates))
    (data / "blockers.json").write_text(json.dumps(blockers))


class AccidentalActivationTests(SimpleTestCase):
    def load(self, mutate: dict[str, Any]) -> CatalogRegistry:
        with TemporaryDirectory() as directory:
            data = Path(directory) / "data"
            shutil.copytree(registry_module.DATA_DIR, data)
            _write_manifest(data, mutate)
            with patch("draft.catalogs.registry.DATA_DIR", data):
                return load_archive()

    def test_temporary_activation_manifest_is_rejected_by_each_gate(self) -> None:
        production = get_registry()
        variants: dict[str, dict[str, Any]] = {
            "open_blockers": {"keep_blockers": True},
            "catalog_unverified": {"catalog": {"catalog_verified": False}},
            "eligibility_unverified": {"catalog": {"eligibility_verified": False}},
            "terms_unverified": {"catalog": {"terms_verified": False}},
            "provenance_unverified": {"provenance_unverified": True},
            "candidate_still_listed": {"keep_candidate": True},
        }
        for name, mutate in variants.items():
            with (
                self.subTest(variant=name),
                self.assertRaises(ConfigurationError) as caught,
            ):
                self.load(mutate)
            self.assertEqual(caught.exception.code, "invalid_registry")
        with TemporaryDirectory() as directory:
            data = Path(directory) / "data"
            shutil.copytree(registry_module.DATA_DIR, data)
            blockers = json.loads((data / "blockers.json").read_text())
            (data / "blockers.json").write_text(
                json.dumps(blockers[:-1]), encoding="utf-8"
            )
            with patch("draft.catalogs.registry.DATA_DIR", data):
                partial = load_archive()
        with self.assertRaisesRegex(AssertionError, "Partially closed gate"):
            assert_release_contract(partial)
        control = self.load({})
        self.assertEqual(control.options(DEADLOCK_GAME_TYPE).availability, "supported")
        self.assertIs(get_registry(), production)
        assert_release_contract(production)
        self.assertEqual(production.options(DEADLOCK_GAME_TYPE).presets, ())
