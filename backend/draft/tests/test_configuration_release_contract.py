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
from draft.catalogs.fixture_profiles import (
    FIXTURE_PROFILES,
    SYNTHETIC_SEQUENCES,
    synthetic_registry,
)
from draft.catalogs.registry import (
    DOTA_GAME_TYPE,
    CatalogRegistry,
    get_registry,
    load_archive,
)
from draft.catalogs.schemas import (
    ArchiveGame,
    CatalogRecord,
    HeroRecord,
    PresetSelection,
)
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
GATED_RELEASE_BLOCKERS = frozenset(
    {
        "deadlock_catalog_unverified",
        "deadlock_eligibility_unverified",
        "deadlock_asset_terms_unverified",
    }
)
COVERAGE_BLOCKER = "deadlock_top_event_coverage_incomplete"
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


def _dota_archive(registry: CatalogRegistry) -> ArchiveGame:
    return next(g for g in archive(registry).games if g.game_type == DOTA_GAME_TYPE)


def _production_only(raw: dict[str, Any]) -> bool:
    try:
        validate_snapshot(raw)
    except ConfigurationError:
        return False
    return True


def assert_release_contract(registry: CatalogRegistry) -> None:
    """Gated (all release blockers open, no Deadlock presets) or fully evidenced."""
    options = registry.options(DEADLOCK_GAME_TYPE)
    release = {b.code for b in options.blockers if b.kind == "release"}
    deadlock_presets = [
        p
        for p in registry.presets
        if any(
            c.game_type == DEADLOCK_GAME_TYPE
            and (c.key, c.version) == (p.catalog_key, p.catalog_version)
            for c in registry.catalogs
        )
    ]
    if release:
        if not GATED_RELEASE_BLOCKERS <= release:
            raise AssertionError(f"Partially closed gate: open {sorted(release)}.")
        if deadlock_presets or options.presets or options.availability != "unavailable":
            raise AssertionError("Gated Deadlock must expose no executable preset.")
        return
    if any(b.kind != "coverage" for b in options.blockers):
        raise AssertionError("Open Deadlock may only carry coverage blockers.")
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

    def test_gated_state_has_no_deadlock_presets_and_all_release_blockers(
        self,
    ) -> None:
        registry = get_registry()
        options = registry.options(DEADLOCK_GAME_TYPE)
        if options.availability == "supported":
            self.skipTest("Evidenced supported state is checked by the contract.")
        kinds = {b.code: b.kind for b in options.blockers}
        self.assertEqual(
            {code for code, kind in kinds.items() if kind == "release"},
            GATED_RELEASE_BLOCKERS,
        )
        self.assertEqual(
            {b.code for b in registry.release_blockers(DEADLOCK_GAME_TYPE)},
            GATED_RELEASE_BLOCKERS,
        )
        self.assertEqual(kinds.get(COVERAGE_BLOCKER), "coverage")
        self.assertEqual(options.presets, ())
        self.assertEqual(options.catalogs, ())
        self.assertEqual(registry.archive(DEADLOCK_GAME_TYPE), ((), ()))

    def test_synthetic_registries_cannot_pass_the_release_contract(self) -> None:
        for profile in sorted(FIXTURE_PROFILES):
            with self.subTest(profile=profile), self.assertRaises(AssertionError):
                assert_release_contract(synthetic_registry(profile))

    def test_production_metadata_never_exposes_synthetic_or_fixture_keys(
        self,
    ) -> None:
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
        self.assertEqual(
            _dota_archive(registry).current_default, registry.current_default
        )

    def test_historical_dota_backfill_identity_remains_covered(self) -> None:
        registry = get_registry()
        frozen = validate_snapshot(FROZEN_DOTA_V1)
        self.assertEqual(registry.recognize(frozen), frozen)
        published = _dota_archive(registry)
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


GATE_ORDER_KEY = "gate-order-16"
GATE_CATALOG_KEY = "gate-deadlock"
GATE_RELEASE_BLOCKER = "gate_release_blocker"


def _is_release(blocker: dict[str, Any]) -> bool:
    return blocker.get("kind", "release") == "release"


def _write_manifest(data: Path, mutate: dict[str, Any]) -> None:
    orders = json.loads((data / "orders.json").read_text())
    candidates = json.loads((data / "candidates.json").read_text())
    blockers = json.loads((data / "blockers.json").read_text())
    sequence = [
        s.model_dump(mode="json") for s in SYNTHETIC_SEQUENCES["synthetic-deadlock-16"]
    ]
    order = {
        "key": GATE_ORDER_KEY,
        "version": "1",
        "game_type": DEADLOCK_GAME_TYPE,
        "team_size": 6,
        "sequence": sequence,
        "sequence_digest": canonical_digest(sequence),
    }
    heroes = tuple(
        HeroRecord(id=i, slug=f"gate-hero-{i}", name=f"Gate hero {i}")
        for i in range(1, 17)
    )
    catalog = CatalogRecord(
        key=GATE_CATALOG_KEY,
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
    source: dict[str, Any] = {
        "id": "gate-source",
        "order_key": GATE_ORDER_KEY,
        "order_version": "1",
        "competition": "Temporary gate fixture",
        "season": "Gate",
        "stage": "Gate",
        "rulebook_version": "Gate 1",
        "source_url": "https://gate.invalid/rules",
        "section": "Gate",
        "retrieved_at": "2026-12-01",
        "source_digest": "1" * 64,
        "limitations": ["Temporary gate fixture."],
        "verified": True,
    }
    for field, value in mutate.get("catalog", {}).items():
        catalog[field] = value
    if mutate.get("provenance_unverified"):
        source = source | {"verified": False, "source_digest": None}
    orders["orders"].append(order)
    orders["provenance"].append(source)
    orders["presets"].append(
        {
            "key": GATE_CATALOG_KEY,
            "version": "1",
            "catalog_key": GATE_CATALOG_KEY,
            "catalog_version": "1",
            "order_key": GATE_ORDER_KEY,
            "order_version": "1",
            "eligible_hero_ids": list(range(1, 17)),
            "provenance_ids": [source["id"]],
            "side_labels": ["Side A", "Side B"],
        }
    )
    if mutate.get("keep_candidate"):
        candidates.append(
            {"order": order, "provenance": [source | {"id": "gate-candidate-source"}]}
        )
    if mutate.get("keep_blockers"):
        blockers.append(
            {
                "game_type": DEADLOCK_GAME_TYPE,
                "code": GATE_RELEASE_BLOCKER,
                "detail": "Temporary gate release blocker.",
                "kind": "release",
            }
        )
    else:
        blockers = [
            b
            for b in blockers
            if not (b["game_type"] == DEADLOCK_GAME_TYPE and _is_release(b))
        ]
    (data / f"{GATE_CATALOG_KEY}-v1.json").write_text(json.dumps(catalog))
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
        control = self.load({})
        options = control.options(DEADLOCK_GAME_TYPE)
        self.assertEqual(options.availability, "supported")
        self.assertIn(GATE_CATALOG_KEY, {p.key for p in options.presets})
        self.assertTrue(all(b.kind == "coverage" for b in options.blockers))
        self.assertIs(get_registry(), production)
        assert_release_contract(production)
        offered = {p.key for p in production.options(DEADLOCK_GAME_TYPE).presets}
        if production.release_blockers(DEADLOCK_GAME_TYPE):
            self.assertEqual(offered, set())
            return
        orders = json.loads(
            (registry_module.DATA_DIR / "orders.json").read_text(encoding="utf-8")
        )
        deadlock_catalogs = {
            (c.key, c.version)
            for c in production.catalogs
            if c.game_type == DEADLOCK_GAME_TYPE
        }
        self.assertEqual(
            offered,
            {
                p["key"]
                for p in orders["presets"]
                if (p["catalog_key"], p["catalog_version"]) in deadlock_catalogs
                and p.get("active", True)
            },
        )

    def test_partial_release_closure_is_rejected(self) -> None:
        with TemporaryDirectory() as directory:
            data = Path(directory) / "data"
            shutil.copytree(registry_module.DATA_DIR, data)
            orders = json.loads((data / "orders.json").read_text())
            orders["presets"] = [
                p for p in orders["presets"] if p["catalog_key"] == "dota"
            ]
            blockers = [
                b
                for b in json.loads((data / "blockers.json").read_text())
                if not (b["game_type"] == DEADLOCK_GAME_TYPE and _is_release(b))
            ] + [
                {
                    "game_type": DEADLOCK_GAME_TYPE,
                    "code": code,
                    "detail": "Gate.",
                    "kind": "release",
                }
                for code in sorted(GATED_RELEASE_BLOCKERS)[1:]
            ]
            (data / "orders.json").write_text(json.dumps(orders), encoding="utf-8")
            (data / "blockers.json").write_text(json.dumps(blockers), encoding="utf-8")
            with patch("draft.catalogs.registry.DATA_DIR", data):
                partial = load_archive()
        with self.assertRaisesRegex(AssertionError, "Partially closed gate"):
            assert_release_contract(partial)

    def test_production_release_blocker_readded_is_rejected(self) -> None:
        if get_registry().release_blockers(DEADLOCK_GAME_TYPE):
            self.skipTest("Gated production has no Deadlock presets to reject.")
        with TemporaryDirectory() as directory:
            data = Path(directory) / "data"
            shutil.copytree(registry_module.DATA_DIR, data)
            blockers = json.loads((data / "blockers.json").read_text())
            blockers.append(
                {
                    "game_type": DEADLOCK_GAME_TYPE,
                    "code": "deadlock_asset_terms_unverified",
                    "detail": "Reverted names and IDs approval.",
                    "kind": "release",
                }
            )
            (data / "blockers.json").write_text(json.dumps(blockers), encoding="utf-8")
            with (
                patch("draft.catalogs.registry.DATA_DIR", data),
                self.assertRaises(ConfigurationError) as caught,
            ):
                load_archive()
        self.assertEqual(caught.exception.code, "invalid_registry")
