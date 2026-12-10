import copy
import hashlib
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase
from pydantic import ValidationError

from draft.catalogs.export_archive import archive
from draft.catalogs.registry import CatalogRegistry, get_registry, load_archive
from draft.catalogs.schemas import (
    ArchiveGame,
    Blocker,
    CatalogRecord,
    DraftConfiguration,
    HeroRecord,
    PresetSelection,
    ShippedArchive,
)
from draft.catalogs.validation import (
    ConfigurationError,
    canonical_digest,
    validate_selection,
    validate_snapshot,
)
from draft.rules.dota import DOTA_RULES
from draft.tests.catalog_fixtures import synthetic_registry

ORDER_16 = (
    ("first", "ban"),
    ("second", "ban"),
    ("first", "pick"),
    ("second", "pick"),
    ("second", "pick"),
    ("first", "pick"),
    ("first", "pick"),
    ("second", "pick"),
    ("second", "ban"),
    ("first", "ban"),
    ("second", "pick"),
    ("first", "pick"),
    ("first", "pick"),
    ("second", "pick"),
    ("second", "pick"),
    ("first", "pick"),
)
ORDER_18 = (
    ("first", "ban"),
    ("second", "ban"),
    ("first", "ban"),
    ("second", "ban"),
    ("first", "pick"),
    ("second", "pick"),
    ("second", "pick"),
    ("first", "pick"),
    ("second", "pick"),
    ("first", "pick"),
    ("second", "ban"),
    ("first", "ban"),
    ("second", "pick"),
    ("first", "pick"),
    ("first", "pick"),
    ("second", "pick"),
    ("first", "pick"),
    ("second", "pick"),
)
COVERAGE_BLOCKERS = {
    "deadlock_top_event_coverage_incomplete",
    "deadlock_eligibility_not_organizer_approved",
    "deadlock_source_unversioned",
    "deadlock_hero_art_unavailable",
    "deadlock_names_ids_pending_review",
}


def dota_v1(registry: CatalogRegistry) -> DraftConfiguration:
    return registry._snapshot(registry._presets[("dota-captains", "1")])


def rebuild(registry: CatalogRegistry, **changes: object) -> CatalogRegistry:
    values = {
        "catalogs": registry.catalogs,
        "orders": registry.orders,
        "presets": registry.presets,
        "provenance": registry.provenance,
        "current_default": registry.current_default,
        "blockers": registry.blockers,
        "candidates": registry.candidates,
    }
    return CatalogRegistry(**(values | changes))


def dota_catalog(registry: CatalogRegistry) -> CatalogRecord:
    return next(c for c in registry.catalogs if c.game_type == 1 and c.key == "dota")


class CatalogRegistryTests(SimpleTestCase):
    def test_dota_baseline_resolves_exact_shipped_rules(self) -> None:
        registry = get_registry()
        snapshot = dota_v1(registry)
        self.assertEqual(snapshot.catalog_key, "dota")
        self.assertEqual(snapshot.catalog_version, "1")
        self.assertEqual(snapshot.sequence_source.key, "dota-captains")
        self.assertEqual(snapshot.eligible_hero_ids, DOTA_RULES.hero_ids)
        self.assertEqual(
            tuple((s.team == "first", s.action) for s in snapshot.sequence),
            DOTA_RULES.sequence,
        )
        self.assertEqual(len(snapshot.sequence), 24)
        for team in ("first", "second"):
            self.assertEqual(
                sum(s.team == team and s.action == "pick" for s in snapshot.sequence), 5
            )
        self.assertEqual(validate_snapshot(snapshot.model_dump(mode="json")), snapshot)
        self.assertEqual(registry.options(1).availability, "supported")
        self.assertEqual(
            dota_catalog(registry).heroes[0].slug, "npc_dota_hero_antimage"
        )
        self.assertIn("10.7.0", dota_catalog(registry).build)

    def test_dota_default_adds_bex_to_baseline(self) -> None:
        registry = get_registry()
        snapshot = registry.default_dota()
        self.assertEqual(snapshot.catalog_version, "2")
        self.assertEqual(snapshot.sequence_source.version, "2")
        self.assertEqual(
            snapshot.eligible_hero_ids, tuple(sorted(DOTA_RULES.hero_ids + (150,)))
        )
        self.assertEqual(snapshot.sequence, dota_v1(registry).sequence)
        self.assertEqual(
            registry.resolve(
                PresetSelection(preset_key="dota-captains", preset_version="1")
            ),
            snapshot,
        )
        catalog = next(
            c for c in registry.catalogs if (c.key, c.version) == ("dota", "2")
        )
        self.assertIn("10.10.0", catalog.build)
        self.assertIn(
            HeroRecord(id=150, slug="npc_dota_hero_bex", name="Bex"), catalog.heroes
        )

    def test_promoted_orders_have_verified_provenance_and_no_candidates(
        self,
    ) -> None:
        registry = get_registry()
        options = registry.options(2)
        self.assertEqual(options.availability, "supported")
        self.assertEqual(registry.candidates, ())
        self.assertEqual({b.code for b in options.blockers}, COVERAGE_BLOCKERS)
        self.assertEqual({b.kind for b in options.blockers}, {"coverage"})
        self.assertEqual(registry.release_blockers(2), ())
        orders = {o.key: o for o in registry.orders if o.game_type == 2}
        self.assertEqual(set(orders), {"deadlock-order-16", "deadlock-order-18"})
        for key, expected in (
            ("deadlock-order-16", ORDER_16),
            ("deadlock-order-18", ORDER_18),
        ):
            order = orders[key]
            self.assertEqual(
                tuple((s.team, s.action) for s in order.sequence), expected
            )
            self.assertEqual(order.team_size, 6)
            for team in ("first", "second"):
                self.assertEqual(
                    sum(s.team == team and s.action == "pick" for s in order.sequence),
                    6,
                )
            with self.assertRaises(ConfigurationError):
                registry.resolve(PresetSelection(preset_key=key, preset_version="1"))
        self.assertEqual(len({o.sequence_digest for o in orders.values()}), 2)
        for source in registry.provenance:
            if source.order_key in orders:
                with self.subTest(source=source.id):
                    self.assertTrue(source.verified)
                    self.assertIsNotNone(source.source_digest)
        self.assertEqual(registry.options(99).availability, "unavailable")

    def test_one_order_many_provenance_records(self) -> None:
        registry = get_registry()
        presets = {p.key: p for p in registry.presets if p.key.startswith("deadlock-")}
        self.assertEqual(
            presets["deadlock-16"].provenance_ids,
            ("dcs-season-3-groups", "apl-season-1", "apl-season-2"),
        )
        self.assertEqual(
            presets["deadlock-18"].provenance_ids, ("dcs-season-3-playoffs",)
        )
        sources = {p.id: p for p in registry.provenance}
        for preset in presets.values():
            for source_id in preset.provenance_ids:
                self.assertEqual(
                    (sources[source_id].order_key, sources[source_id].order_version),
                    (preset.order_key, preset.order_version),
                )

    def test_new_preset_version_keeps_v1_recognized(self) -> None:
        registry = get_registry()
        selection = PresetSelection(preset_key="deadlock-16", preset_version="1")
        stored = registry.resolve(selection)
        v1 = next(p for p in registry.presets if p.key == "deadlock-16")
        later = next(
            p for p in registry.provenance if p.id == "dcs-season-3-groups"
        ).model_copy(update={"id": "later-event-groups", "competition": "Later event"})
        retired = v1.model_copy(
            update={
                "active": False,
                "successor": PresetSelection(
                    preset_key="deadlock-16", preset_version="2"
                ),
            }
        )
        v2 = v1.model_copy(
            update={"version": "2", "provenance_ids": v1.provenance_ids + (later.id,)}
        )
        bumped = rebuild(
            registry,
            provenance=registry.provenance + (later,),
            presets=tuple(retired if p is v1 else p for p in registry.presets) + (v2,),
        )
        self.assertEqual(bumped.recognize(stored), stored)
        resolved = bumped.resolve(selection)
        self.assertEqual(resolved.sequence_source.version, "2")
        self.assertEqual(resolved.sequence_digest, stored.sequence_digest)
        self.assertEqual(
            [p.version for p in bumped.options(2).presets if p.key == "deadlock-16"],
            ["2"],
        )

    def test_editing_v1_provenance_breaks_recognition(self) -> None:
        registry = get_registry()
        stored = registry.resolve(
            PresetSelection(preset_key="deadlock-16", preset_version="1")
        )
        edited = rebuild(
            registry,
            presets=tuple(
                p.model_copy(update={"provenance_ids": p.provenance_ids[:1]})
                if p.key == "deadlock-16"
                else p
                for p in registry.presets
            ),
        )
        with self.assertRaises(ConfigurationError) as caught:
            edited.recognize(stored)
        self.assertEqual(caught.exception.code, "unknown_configuration")

    def test_deadlock_options_payload(self) -> None:
        registry = get_registry()
        options = registry.options(2)
        self.assertEqual(options.availability, "supported")
        self.assertIsNone(options.current_default)
        self.assertEqual([c.key for c in options.catalogs], ["deadlock"])
        catalog = options.catalogs[0]
        self.assertTrue(
            catalog.catalog_verified
            and catalog.eligibility_verified
            and catalog.terms_verified
        )
        self.assertEqual(
            [(p.key, p.version, p.action_count) for p in options.presets],
            [("deadlock-16", "1", 16), ("deadlock-18", "1", 18)],
        )
        pool = tuple(sorted(h.id for h in catalog.heroes))
        for preset in options.presets:
            with self.subTest(preset=preset.key):
                self.assertEqual(preset.team_size, 6)
                self.assertEqual(preset.catalog_key, "deadlock")
                self.assertEqual(preset.eligible_count, len(catalog.heroes))
                self.assertEqual(preset.eligibility_mode, "current_pool")
                self.assertEqual(preset.side_labels, ("Side A", "Side B"))
                snapshot = registry.resolve(
                    PresetSelection(preset_key=preset.key, preset_version="1")
                )
                self.assertEqual(snapshot.eligible_hero_ids, pool)
                self.assertFalse({86, 88} & set(pool))
        self.assertEqual({b.kind for b in options.blockers}, {"coverage"})

    def test_no_overclaim_in_labels(self) -> None:
        overclaim = re.compile(r"\b(official|endorsed|sanctioned|approved)\b", re.I)
        for source in get_registry().provenance:
            for field in ("competition", "season", "stage"):
                with self.subTest(source=source.id, field=field):
                    self.assertIsNone(overclaim.search(getattr(source, field)))

    def test_disclaimers_present(self) -> None:
        sources = {p.id: p for p in get_registry().provenance}
        for source_id in ("dcs-season-3-groups", "dcs-season-3-playoffs"):
            with self.subTest(source=source_id):
                self.assertTrue(
                    any(
                        "No publisher endorsement" in line
                        for line in sources[source_id].limitations
                    )
                )
        for source in sources.values():
            if source.order_key.startswith("deadlock-"):
                self.assertFalse(
                    any("Candidate only" in line for line in source.limitations)
                )

    def test_synthetic_orders_need_explicit_registry(self) -> None:
        registry = synthetic_registry()
        for suffix, expected in (("16", ORDER_16), ("18", ORDER_18)):
            snapshot = registry.resolve(
                PresetSelection(
                    preset_key=f"synthetic-deadlock-{suffix}", preset_version="1"
                )
            )
            self.assertEqual(
                tuple((s.team, s.action) for s in snapshot.sequence), expected
            )
            self.assertEqual(snapshot.eligible_hero_ids[0], 1)
            self.assertEqual(
                validate_snapshot(snapshot.model_dump(mode="json"), registry=registry),
                snapshot,
            )
            with self.assertRaises(ConfigurationError):
                validate_snapshot(snapshot.model_dump(mode="json"))
        self.assertFalse(
            [p for p in get_registry().options(2).presets if "synthetic" in p.key]
        )

    def test_canonical_digest_has_cross_language_encoding(self) -> None:
        value = {"z": ["é", 2, 1], "a": "名字"}
        encoded = '{"a":"名字","z":["é",2,1]}'.encode("utf-8")
        self.assertEqual(canonical_digest(value), hashlib.sha256(encoded).hexdigest())
        self.assertNotEqual(canonical_digest([1, 2]), canonical_digest([2, 1]))
        snapshot = get_registry().default_dota()
        self.assertEqual(
            snapshot.pool_digest, canonical_digest(list(snapshot.eligible_hero_ids))
        )
        self.assertEqual(
            snapshot.sequence_digest,
            canonical_digest([s.model_dump(mode="json") for s in snapshot.sequence]),
        )
        catalog = dota_catalog(get_registry())
        self.assertEqual(
            catalog.digest,
            canonical_digest([h.model_dump(mode="json") for h in catalog.heroes]),
        )

    def test_selection_rejects_coercion_extras_and_unknown_schema(self) -> None:
        valid = {
            "schema_version": 1,
            "preset_key": "dota-captains",
            "preset_version": "1",
        }
        for update in (
            {"schema_version": True},
            {"schema_version": 2},
            {"preset_key": ""},
            {"preset_key": " "},
            {"preset_version": 1},
            {"sequence": []},
            {"registry": "synthetic-v1"},
        ):
            with self.subTest(update=update), self.assertRaises(ConfigurationError):
                validate_selection(valid | update)
        self.assertEqual(validate_selection(valid).preset_key, "dota-captains")

    def test_snapshot_rejects_bad_shapes_bounds_digests_and_identities(self) -> None:
        raw = get_registry().default_dota().model_dump(mode="json")
        mutations = [
            {"eligible_hero_ids": []},
            {"eligible_hero_ids": [1, 1]},
            {"eligible_hero_ids": [True]},
            {"eligible_hero_ids": [1.0]},
            {"eligible_hero_ids": ["1"]},
            {"eligible_hero_ids": [0]},
            {"eligible_hero_ids": [32768]},
            {"eligible_hero_ids": list(range(1, 1026))},
            {"eligible_hero_ids": [1]},
            {"sequence": []},
            {"sequence": [{"team": "first", "action": "pick"}] * 129},
            {"sequence": [{"team": "radiant", "action": "pick"}]},
            {
                "sequence_source": {
                    "kind": "template",
                    "key": "dota-captains",
                    "version": "1",
                }
            },
            {"schema_version": True},
            {"game_type": True},
            {"team_size": True},
            {"catalog_version": "999"},
            {"catalog_key": "missing"},
            {"catalog_digest": "0" * 64},
            {"pool_digest": "0" * 64},
            {"sequence_digest": "0" * 64},
            {"provenance_ids": []},
            {"side_labels": ["wrong", "labels"]},
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation), self.assertRaises(ConfigurationError):
                validate_snapshot(raw | mutation)
        altered = copy.deepcopy(raw)
        altered["eligible_hero_ids"].reverse()
        altered["pool_digest"] = canonical_digest(altered["eligible_hero_ids"])
        with self.assertRaises(ConfigurationError):
            validate_snapshot(altered)

    def test_raw_json_size_depth_and_non_json_guards(self) -> None:
        for raw in (
            {"x": "x" * 4097},
            {"x": [[[[[1]]]]]},
            {1: "bad"},
            {"x": float("nan")},
            {"x": object()},
        ):
            with (
                self.subTest(raw_type=type(raw)),
                self.assertRaises(ConfigurationError),
            ):
                validate_selection(raw)
        raw = get_registry().default_dota().model_dump(mode="json")
        for value in ("x" * 262145, [[[[[[[[[[[[[1]]]]]]]]]]]]]):
            with self.assertRaises(ConfigurationError):
                validate_snapshot(raw | {"extra": value})
        circular: dict[str, object] = {}
        circular["self"] = circular
        with self.assertRaises(ConfigurationError):
            validate_snapshot(circular)

    def test_catalog_rejects_bad_records_duplicates_and_too_small_pool(self) -> None:
        raw = dota_catalog(get_registry()).model_dump(mode="json")
        for heroes in (
            [{"id": True, "slug": "x", "name": "X"}],
            [{"id": 1, "slug": "", "name": "X"}],
            [{"id": 1, "slug": "x", "name": " "}],
            [raw["heroes"][0]] * 2,
        ):
            with self.subTest(heroes=heroes), self.assertRaises(ValidationError):
                CatalogRecord.model_validate(raw | {"heroes": heroes})
        registry = synthetic_registry()
        preset = registry.presets[-1].model_copy(update={"eligible_hero_ids": (1,)})
        with self.assertRaises(ConfigurationError):
            rebuild(registry, presets=registry.presets[:-1] + (preset,))

    def test_successor_resolution_and_retired_snapshot_recognition(self) -> None:
        old = synthetic_registry()
        bumped = synthetic_registry("synthetic-v2")
        selection = PresetSelection(
            preset_key="synthetic-deadlock-16", preset_version="1"
        )
        previous = old.resolve(selection)
        current = bumped.resolve(selection)
        self.assertEqual(current.sequence_source.version, "2")
        self.assertEqual(previous.sequence_source.version, "1")
        self.assertEqual(
            validate_snapshot(previous.model_dump(mode="json"), registry=bumped),
            previous,
        )
        self.assertEqual(bumped.default_dota().catalog_version, "3")
        self.assertEqual(
            validate_snapshot(
                get_registry().default_dota().model_dump(mode="json"), registry=bumped
            ).catalog_version,
            "2",
        )
        self.assertNotIn(
            "1",
            [p.version for p in bumped.options(2).presets if "synthetic" in p.key],
        )
        with self.assertRaises(ConfigurationError) as caught:
            synthetic_registry("synthetic-withdrawn").resolve(selection)
        self.assertEqual(caught.exception.code, "hero_draft_preset_stale")

    def test_registry_rejects_duplicate_versions_reused_ids_and_bad_successors(
        self,
    ) -> None:
        registry = synthetic_registry("synthetic-v2")
        with self.assertRaises(ConfigurationError):
            rebuild(registry, catalogs=registry.catalogs + (dota_catalog(registry),))
        with self.assertRaises(ConfigurationError):
            rebuild(registry, presets=registry.presets + (registry.presets[0],))
        changed = registry.catalogs[-1]
        heroes = (HeroRecord(id=1, slug="wrong-hero", name="Wrong"),) + changed.heroes[
            1:
        ]
        changed = changed.model_copy(
            update={
                "heroes": heroes,
                "digest": canonical_digest([h.model_dump(mode="json") for h in heroes]),
            }
        )
        with self.assertRaises(ConfigurationError):
            rebuild(registry, catalogs=registry.catalogs[:-1] + (changed,))
        old = next(
            p
            for p in registry.presets
            if p.key == "synthetic-deadlock-16" and p.version == "1"
        )
        for successor in (
            PresetSelection(preset_key="synthetic-deadlock-18", preset_version="2"),
            PresetSelection(preset_key=old.key, preset_version="1"),
            PresetSelection(preset_key=old.key, preset_version="999"),
        ):
            bad = old.model_copy(update={"successor": successor})
            presets = tuple(bad if p is old else p for p in registry.presets)
            with (
                self.subTest(successor=successor),
                self.assertRaises(ConfigurationError),
            ):
                rebuild(registry, presets=presets)

    def test_unready_catalog_or_provenance_cannot_be_executable(self) -> None:
        registry = synthetic_registry()
        for field in ("catalog_verified", "eligibility_verified", "terms_verified"):
            catalog = registry.catalogs[-1]
            catalog = catalog.model_copy(update={field: False})
            with self.subTest(field=field), self.assertRaises(ConfigurationError):
                rebuild(registry, catalogs=registry.catalogs[:-1] + (catalog,))
        source = registry.provenance[-1].model_copy(update={"verified": False})
        with self.assertRaises(ConfigurationError):
            rebuild(registry, provenance=registry.provenance[:-1] + (source,))
        gate = Blocker(game_type=2, code="catalog_gate", detail="Gate.", kind="release")
        with self.assertRaises(ConfigurationError):
            rebuild(registry, blockers=(gate,))

    def test_coverage_blockers_do_not_gate_presets(self) -> None:
        coverage = Blocker(
            game_type=2, code="coverage_gap", detail="Coverage gap.", kind="coverage"
        )
        registry = rebuild(synthetic_registry(), blockers=(coverage,))
        options = registry.options(2)
        self.assertEqual(options.availability, "supported")
        self.assertTrue(options.presets)
        self.assertEqual(options.blockers, (coverage,))
        self.assertEqual(options.blockers[0].kind, "coverage")
        self.assertEqual(registry.release_blockers(2), ())

    def test_release_blocker_gates_presets(self) -> None:
        blockers = (
            Blocker(game_type=2, code="coverage_gap", detail="Gap.", kind="coverage"),
            Blocker(game_type=2, code="release_gap", detail="Gap.", kind="release"),
        )
        with self.assertRaises(ConfigurationError) as caught:
            rebuild(synthetic_registry(), blockers=blockers)
        self.assertEqual(caught.exception.code, "invalid_registry")
        self.assertEqual(
            Blocker(game_type=2, code="implicit", detail="Gap.").kind, "release"
        )

    def test_options_expose_side_labels_eligible_count_and_mode(self) -> None:
        registry = rebuild(
            synthetic_registry(),
            presets=tuple(
                p.model_copy(update={"side_labels": ("Side A", "Side B")})
                for p in synthetic_registry().presets
            ),
        )
        for game_type in (1, 2):
            presets = {(p.key, p.version): p for p in registry.presets}
            for option in registry.options(game_type).presets:
                with self.subTest(preset=option.key):
                    source = presets[(option.key, option.version)]
                    self.assertEqual(option.side_labels, ("Side A", "Side B"))
                    self.assertEqual(
                        option.eligible_count, len(source.eligible_hero_ids)
                    )
                    self.assertEqual(option.eligibility_mode, "current_pool")

    def test_returned_snapshots_and_archives_cannot_mutate_registry(self) -> None:
        registry = get_registry()
        expected = registry.default_dota().eligible_hero_ids
        raw = registry.default_dota().model_dump(mode="json")
        raw["eligible_hero_ids"].clear()
        self.assertEqual(registry.default_dota().eligible_hero_ids, expected)
        self.assertEqual(len(expected), 128)
        with self.assertRaises(ValidationError):
            dota_catalog(registry).heroes[0].slug = "wrong"
        with self.assertRaises(AttributeError):
            registry.catalogs = ()

    def test_append_only_archive_loads_new_catalog_versions_without_code_changes(
        self,
    ) -> None:
        fixture = synthetic_registry("synthetic-v2")
        with TemporaryDirectory() as directory:
            data = Path(directory)
            for catalog in fixture.catalogs:
                (data / f"{catalog.key}-v{catalog.version}.json").write_text(
                    catalog.model_dump_json()
                )
            (data / "orders.json").write_text(
                json.dumps(
                    {
                        "orders": [
                            order.model_dump(mode="json") for order in fixture.orders
                        ],
                        "presets": [
                            preset.model_dump(mode="json") for preset in fixture.presets
                        ],
                        "provenance": [
                            source.model_dump(mode="json")
                            for source in fixture.provenance
                        ],
                        "current_default": fixture.current_default.model_dump(
                            mode="json"
                        ),
                    }
                )
            )
            (data / "blockers.json").write_text("[]")
            (data / "candidates.json").write_text("[]")
            with patch("draft.catalogs.registry.DATA_DIR", data):
                loaded = load_archive()
            self.assertEqual(loaded.default_dota().catalog_version, "3")
            self.assertEqual(
                validate_snapshot(
                    get_registry().default_dota().model_dump(mode="json"),
                    registry=loaded,
                ).catalog_version,
                "2",
            )

    def test_registry_indexes_cannot_be_mutated(self) -> None:
        registry = synthetic_registry()
        with self.assertRaises(TypeError):
            registry._presets[("dota-captains", "1")] = registry.presets[-1]

    def test_registered_provenance_requires_source_fingerprint(self) -> None:
        registry = synthetic_registry()
        source = registry.provenance[-1].model_copy(update={"source_digest": None})
        with self.assertRaises(ConfigurationError):
            rebuild(registry, provenance=registry.provenance[:-1] + (source,))

    def test_baseline_metadata_hash_is_pinned(self) -> None:
        path = Path(__file__).parents[1] / "catalogs/data/dota-v1.json"
        manifest = json.loads(path.read_text())
        self.assertEqual(
            manifest["source_digest"],
            "a975b2272938b732b27a7c53c526bfcdf8377d68859457cd33b47a4d993bbb3a",
        )
        self.assertEqual(len(manifest["heroes"]), 127)
        manifest = json.loads((path.parent / "dota-v2.json").read_text())
        self.assertEqual(
            manifest["source_digest"],
            "451402e4546b87f25e29f9262a3022435392add7b34e219c01facc7771865ce6",
        )
        self.assertEqual(len(manifest["heroes"]), 128)


class ShippedArchiveTests(SimpleTestCase):
    def assert_round_trips(self, registry: CatalogRegistry) -> ShippedArchive:
        shipped = archive(registry)
        self.assertEqual(
            ShippedArchive.model_validate(shipped.model_dump(mode="json")), shipped
        )
        self.assertEqual(
            [g.game_type for g in shipped.games],
            sorted({c.game_type for c in registry.catalogs}),
        )
        for game in shipped.games:
            with self.subTest(game_type=game.game_type):
                self.assertEqual(
                    (game.catalogs, game.configurations),
                    registry.archive(game.game_type),
                )
                self.assertEqual(
                    game.current_default,
                    registry.current_default if game.game_type == 1 else None,
                )
        return shipped

    def test_shipped_archive_round_trips(self) -> None:
        shipped = self.assert_round_trips(get_registry())
        self.assertEqual(shipped.games[0].game_type, 1)
        if get_registry().release_blockers(2):
            self.assertEqual([g.game_type for g in shipped.games], [1])
        else:
            self.assertEqual([g.game_type for g in shipped.games], [1, 2])
            self.assertIsNone(shipped.games[1].current_default)
            self.assertEqual(
                [c.sequence_source.key for c in shipped.games[1].configurations],
                ["deadlock-16", "deadlock-18"],
            )

    def test_synthetic_archive_carries_each_game(self) -> None:
        shipped = self.assert_round_trips(synthetic_registry())
        self.assertEqual([g.game_type for g in shipped.games], [1, 2])

    def test_shipped_archive_rejects_unsorted_duplicate_or_foreign_games(
        self,
    ) -> None:
        dota = archive(get_registry()).games[0]
        deadlock = archive(synthetic_registry()).games[1]
        for games in ((deadlock, dota), (dota, dota), ()):
            with self.subTest(games=[g.game_type for g in games]):
                with self.assertRaises(ValidationError):
                    ShippedArchive(games=games)
        with self.assertRaises(ValidationError):
            ArchiveGame(
                game_type=2,
                current_default=None,
                catalogs=dota.catalogs,
                configurations=(),
            )
