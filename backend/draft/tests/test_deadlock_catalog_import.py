import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr
from pathlib import Path
from unittest import skipIf, skipUnless

from django.test import SimpleTestCase

from draft.catalogs import import_deadlock, validation
from draft.catalogs.import_deadlock import (
    ImportFormatError,
    build_catalog,
    main,
    parse_kv3_heroes,
    parse_localization,
    parse_steam_inf,
)
from draft.catalogs.registry import DATA_DIR, get_registry

FIXTURES = Path(__file__).resolve().parent / "data" / "deadlock"
VDATA = FIXTURES / "heroes.vdata"
NAMES = FIXTURES / "citadel_gc_hero_names_english.txt"
STEAM_INF = FIXTURES / "steam.inf"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
MODULE = Path(import_deadlock.__file__).resolve()
REPO_ROOT = MODULE.parents[3]
JUST = shutil.which("just")
PROMOTED_CATALOG = DATA_DIR / "deadlock-v1.json"
IMPORTED_CATALOG = DATA_DIR / "imports" / "deadlock-v1.json"
MANIFEST = DATA_DIR / "imports" / "deadlock-v1.manifest.json"
SOURCES = DATA_DIR / "sources"
HEADER_KEYS = ("Source", "Retrieved", "Section")
DEADLOCK_GAME_TYPE = 2


def _committed_catalog() -> dict[str, object]:
    path = PROMOTED_CATALOG if PROMOTED_CATALOG.is_file() else IMPORTED_CATALOG
    return json.loads(path.read_text(encoding="utf-8"))


def _committed_manifest() -> dict[str, object]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _extract_header(path: Path) -> dict[str, str]:
    header: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition(": ")
        if not sep or key not in (*HEADER_KEYS, "Capture"):
            break
        header[key] = value
    return header


def _deadlock_provenance() -> list[dict[str, object]]:
    orders = json.loads((DATA_DIR / "orders.json").read_text(encoding="utf-8"))
    candidates = json.loads((DATA_DIR / "candidates.json").read_text(encoding="utf-8"))
    deadlock_orders = {
        o["key"] for o in orders["orders"] if o["game_type"] == DEADLOCK_GAME_TYPE
    }
    records = [p for p in orders["provenance"] if p["order_key"] in deadlock_orders]
    for candidate in candidates:
        if candidate["order"]["game_type"] == DEADLOCK_GAME_TYPE:
            records += candidate["provenance"]
    return records


def _build(
    editorial: dict[str, object] | None = None,
) -> tuple[dict[str, object], dict[str, object]]:
    return build_catalog(
        vdata=VDATA.read_bytes(),
        names=NAMES.read_bytes(),
        steam_inf=STEAM_INF.read_bytes(),
        commit=COMMIT,
        retrieved_at="2026-12-10",
        editorial=editorial or {},
    )


def _cli_args(out_dir: Path) -> list[str]:
    return [
        "--vdata",
        str(VDATA),
        "--names",
        str(NAMES),
        "--steam-inf",
        str(STEAM_INF),
        "--commit",
        COMMIT,
        "--retrieved-at",
        "2026-12-10",
        "--out-dir",
        str(out_dir),
    ]


class ParserTests(SimpleTestCase):
    def test_parse_kv3_heroes_reads_flags(self) -> None:
        heroes = parse_kv3_heroes(VDATA.read_text(encoding="utf-8"))
        self.assertEqual(
            heroes["hero_alpha"],
            {
                "m_HeroID": 1,
                "m_eHeroDevelopmentState": "EHeroDevState_Release",
                "m_bDisabled": False,
                "m_bInDevelopment": False,
            },
        )
        self.assertEqual(heroes["hero_base"]["_not_pickable"], 2)
        self.assertNotIn("m_eHeroDevelopmentState", heroes["hero_bomber"])

    def test_flags_resolve_through_base_chain(self) -> None:
        heroes = parse_kv3_heroes(VDATA.read_text(encoding="utf-8"))
        self.assertEqual(
            heroes["hero_inherits"],
            {
                "m_HeroID": 90,
                "m_eHeroDevelopmentState": "EHeroDevState_Release",
                "m_bDisabled": False,
                "m_bInDevelopment": True,
            },
        )

    def test_hero_id_and_template_marker_are_not_inherited(self) -> None:
        heroes = parse_kv3_heroes(
            "{\n\thero_t = { _not_pickable = 2 m_HeroID = 7 m_bDisabled = true }\n"
            '\thero_x = { _base = "hero_t" }\n}\n'
        )
        self.assertEqual(heroes["hero_x"], {"m_bDisabled": True})

    def test_bad_base_references_fail_loudly(self) -> None:
        bad = [
            '{\n\thero_x = { m_HeroID = 1 _base = "hero_missing" }\n}\n',
            '{\n\thero_x = { m_HeroID = 1 _base = "generic_data_type" }\n'
            '\tgeneric_data_type = "CitadelHeroData_t"\n}\n',
            '{\n\thero_x = { _base = "hero_y" }\n\thero_y = { _base = "hero_x" }\n}\n',
            "{\n\thero_x = { m_HeroID = 1 _base = 5 }\n}\n",
        ]
        for text in bad:
            with self.subTest(text=text), self.assertRaises(ImportFormatError):
                parse_kv3_heroes(text)

    def test_unknown_top_level_syntax_fails_loudly(self) -> None:
        bad = [
            '{\n\tgeneric_data_type = "CitadelHeroData_t"\n\thero_x = 5\n}\n',
            "{\n\tweird_key = { }\n}\n",
            "{\n\thero_x = { m_HeroID = 1 }\n} trailing\n",
            "{\n\thero_x { m_HeroID = 1 }\n}\n",
            "{\n\thero_x = { m_HeroID = 1 }\n\thero_x = { m_HeroID = 2 }\n}\n",
            "{\n\thero_x = { m_HeroID = 1 ~ }\n}\n",
            '{\n\thero_x = { m_HeroID = "1" }\n}\n',
        ]
        for text in bad:
            with self.subTest(text=text), self.assertRaises(ImportFormatError):
                parse_kv3_heroes(text)

    def test_parse_localization_and_steam_inf(self) -> None:
        names = parse_localization(NAMES.read_text(encoding="utf-8-sig"))
        self.assertEqual(names["hero_alpha:n"], "Alpha Prime")
        inf = parse_steam_inf(STEAM_INF.read_text(encoding="utf-8"))
        self.assertEqual(inf["ClientVersion"], "100")
        with self.assertRaises(ImportFormatError):
            parse_localization('"lang" { "Tokens" { "a" "b" [$X360] } }')
        with self.assertRaises(ImportFormatError):
            parse_steam_inf("ClientVersion=1\nnot a field\n")


class BuildCatalogTests(SimpleTestCase):
    def test_synthetic_vdata_produces_released_heroes_only(self) -> None:
        catalog, _ = _build()
        self.assertEqual(
            catalog["heroes"], [{"id": 1, "slug": "alpha", "name": "Alpha Prime"}]
        )
        self.assertEqual((catalog["key"], catalog["version"]), ("deadlock", "1"))
        self.assertEqual(catalog["game_type"], 2)
        self.assertEqual(
            catalog["build"],
            "100 (SourceRevision 12345, VersionDate Jan 02 2026)",
        )
        self.assertEqual(
            catalog["source_url"],
            "https://github.com/SteamDatabase/GameTracking-Deadlock/blob/"
            f"{COMMIT}/game/citadel/pak01_dir/scripts/heroes.vdata",
        )
        self.assertEqual(
            catalog["source_digest"], hashlib.sha256(VDATA.read_bytes()).hexdigest()
        )
        self.assertEqual(catalog["retrieved_at"], "2026-12-10")
        self.assertFalse(catalog["catalog_verified"])

    def test_digest_matches_registry_canonical_digest(self) -> None:
        catalog, manifest = _build()
        self.assertIs(import_deadlock.canonical_digest, validation.canonical_digest)
        self.assertEqual(
            catalog["digest"], validation.canonical_digest(catalog["heroes"])
        )
        self.assertEqual(manifest["normalized_digest"], catalog["digest"])

    def test_excluded_reasons_cover_each_flag(self) -> None:
        _, manifest = _build()
        self.assertEqual(
            manifest["excluded"],
            [
                {"id": 55, "class_name": "hero_targetdummy", "reason": "debug_only"},
                {"id": 56, "class_name": "hero_bomber", "reason": "disabled"},
                {"id": 61, "class_name": "hero_shelved", "reason": "not_released"},
                {"id": 86, "class_name": "hero_prototype", "reason": "in_development"},
                {"id": 90, "class_name": "hero_inherits", "reason": "in_development"},
            ],
        )

    def test_templates_are_recorded(self) -> None:
        _, manifest = _build()
        self.assertEqual(manifest["templates"], ["hero_base", "hero_wip_base"])

    def test_include_in_development_override(self) -> None:
        catalog, manifest = _build({"include_in_development": (86,)})
        self.assertEqual([h["id"] for h in catalog["heroes"]], [1, 86])
        self.assertNotIn(86, [e["id"] for e in manifest["excluded"]])
        self.assertEqual(manifest["include_in_development"], [86])

    def test_include_in_development_rejects_other_heroes(self) -> None:
        for hero_id in (1, 56, 999):
            with self.subTest(hero_id=hero_id), self.assertRaises(ImportFormatError):
                _build({"include_in_development": (hero_id,)})

    def test_editorial_lists_are_type_checked(self) -> None:
        for editorial in (
            {"include_in_development": ["86"]},
            {"include_in_development": [True]},
            {"include_in_development": 86},
            {"notes": "Spot-checked."},
            {"notes": [1]},
        ):
            with self.subTest(editorial=editorial):
                with self.assertRaisesRegex(ImportFormatError, "must be a list"):
                    _build(editorial)

    def test_editorial_fields_carry_over(self) -> None:
        _, first = _build()
        verification = {"result": "match", "files": first["files"]}
        catalog, manifest = _build(
            {
                "eligibility_policy": "Policy.",
                "data_terms": "Terms.",
                "asset_terms": "No Deadlock hero images are hosted.",
                "catalog_verified": True,
                "eligibility_verified": True,
                "terms_verified": False,
                "verification": verification,
                "source_commit": COMMIT,
                "normalized_digest": first["normalized_digest"],
            }
        )
        self.assertEqual(catalog["eligibility_policy"], "Policy.")
        self.assertEqual(catalog["data_terms"], "Terms.")
        self.assertTrue(catalog["catalog_verified"])
        self.assertTrue(catalog["eligibility_verified"])
        self.assertFalse(catalog["terms_verified"])
        self.assertEqual(manifest["verification"], verification)

    def test_catalog_verified_requires_a_matching_check_record(self) -> None:
        _, first = _build()
        files = first["files"]
        other_files = [dict(files[0], sha256="0" * 64), *files[1:]]
        for label, extra in (
            ("no record", {}),
            ("not a match", {"verification": {"result": "drift", "files": files}}),
            (
                "other files",
                {"verification": {"result": "match", "files": other_files}},
            ),
            (
                "other commit",
                {
                    "verification": {"result": "match", "files": files},
                    "source_commit": "f" * 40,
                },
            ),
            (
                "other digest",
                {
                    "verification": {"result": "match", "files": files},
                    "normalized_digest": "stale",
                },
            ),
            (
                "other importer",
                {
                    "verification": {
                        "result": "match",
                        "files": files,
                        "importer_version": "0",
                    }
                },
            ),
        ):
            with self.subTest(label):
                catalog, manifest = _build({"catalog_verified": True, **extra})
                self.assertFalse(catalog["catalog_verified"])
                self.assertIsNone(manifest["verification"])

    def test_git_blob_ids_and_sha256_recorded(self) -> None:
        _, manifest = _build()
        self.assertEqual(
            manifest["source_repo"],
            "https://github.com/SteamDatabase/GameTracking-Deadlock",
        )
        self.assertEqual(manifest["source_commit"], COMMIT)
        self.assertIsNone(manifest["verification"])
        self.assertEqual(manifest["importer_version"], import_deadlock.IMPORTER_VERSION)
        self.assertEqual(manifest["steam_inf"]["SourceRevision"], "12345")
        local = {
            "game/citadel/pak01_dir/scripts/heroes.vdata": VDATA,
            "game/citadel/resource/localization/citadel_gc_hero_names/"
            "citadel_gc_hero_names_english.txt": NAMES,
            "game/citadel/steam.inf": STEAM_INF,
        }
        self.assertEqual([f["path"] for f in manifest["files"]], list(local))
        for entry in manifest["files"]:
            content = local[entry["path"]].read_bytes()
            with self.subTest(path=entry["path"]):
                self.assertEqual(entry["size"], len(content))
                self.assertEqual(entry["sha256"], hashlib.sha256(content).hexdigest())
                self.assertEqual(
                    entry["git_blob_id"],
                    hashlib.sha1(
                        b"blob %d\0" % len(content) + content, usedforsecurity=False
                    ).hexdigest(),
                )

    def test_slugs_are_stable_class_names(self) -> None:
        catalog, _ = _build({"include_in_development": (86,)})
        self.assertEqual(
            {h["id"]: h["slug"] for h in catalog["heroes"]},
            {1: "alpha", 86: "prototype"},
        )

    def test_missing_name_fails_loudly(self) -> None:
        names = NAMES.read_bytes().replace(b'"hero_alpha:n"', b'"hero_other:n"')
        with self.assertRaises(ImportFormatError):
            build_catalog(
                vdata=VDATA.read_bytes(),
                names=names,
                steam_inf=STEAM_INF.read_bytes(),
                commit=COMMIT,
                retrieved_at="2026-12-10",
                editorial={},
            )


class CliTests(SimpleTestCase):
    def test_check_mode_passes_on_match_and_fails_on_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.assertEqual(main(_cli_args(out)), 0)
            catalog_path = out / "deadlock-v1.json"
            manifest_path = out / "deadlock-v1.manifest.json"
            written = catalog_path.read_bytes(), manifest_path.read_bytes()
            self.assertEqual(main([*_cli_args(out), "--check"]), 0)
            self.assertEqual(
                (catalog_path.read_bytes(), manifest_path.read_bytes()), written
            )
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            catalog["heroes"][0]["name"] = "Renamed"
            catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
            drifted = catalog_path.read_bytes()
            self.assertEqual(main([*_cli_args(out), "--check"]), 1)
            self.assertEqual(catalog_path.read_bytes(), drifted)

    def test_check_mode_fails_on_manifest_drift_and_missing_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.assertEqual(main([*_cli_args(out), "--check"]), 1)
            main(_cli_args(out))
            manifest_path = out / "deadlock-v1.manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["excluded"] = manifest["excluded"][1:]
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertEqual(main([*_cli_args(out), "--check"]), 1)

    def test_rerun_preserves_editorial_notes_and_verification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            main(_cli_args(out))
            catalog_path = out / "deadlock-v1.json"
            manifest_path = out / "deadlock-v1.manifest.json"
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            catalog["data_terms"] = "Cited terms."
            catalog["catalog_verified"] = True
            catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["notes"] = ["Spot-checked."]
            verification = {"result": "match", "files": manifest["files"]}
            manifest["verification"] = verification
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertEqual(main(_cli_args(out)), 0)
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(catalog["data_terms"], "Cited terms.")
            self.assertTrue(catalog["catalog_verified"])
            self.assertEqual(manifest["notes"], ["Spot-checked."])
            self.assertEqual(manifest["verification"], verification)
            self.assertEqual(manifest["verification"]["files"], manifest["files"])
            self.assertEqual(main([*_cli_args(out), "--check"]), 0)

    def test_rerun_with_editorial_include_list_rebuilds_heroes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            main(_cli_args(out))
            manifest_path = out / "deadlock-v1.manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["include_in_development"] = [86]
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertEqual(main(_cli_args(out)), 0)
            catalog = json.loads((out / "deadlock-v1.json").read_text(encoding="utf-8"))
            self.assertEqual([h["id"] for h in catalog["heroes"]], [1, 86])

    def test_rerun_with_changed_inputs_clears_verification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            main(_cli_args(out))
            catalog_path = out / "deadlock-v1.json"
            manifest_path = out / "deadlock-v1.manifest.json"
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            catalog["catalog_verified"] = True
            catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["verification"] = {"result": "match", "files": manifest["files"]}
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

            renamed = Path(tmp) / NAMES.name
            renamed.write_bytes(
                NAMES.read_bytes().replace(b"Alpha Prime", b"Alpha Renamed")
            )
            args = _cli_args(out)
            args[args.index("--names") + 1] = str(renamed)
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                self.assertEqual(main(args), 0)
            self.assertIn("run --check", stderr.getvalue())
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(catalog["heroes"][0]["name"], "Alpha Renamed")
            self.assertFalse(catalog["catalog_verified"])
            self.assertIsNone(manifest["verification"])

    def test_unreadable_inputs_fail_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            args = _cli_args(out)
            args[args.index("--vdata") + 1] = str(out / "missing.vdata")
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                self.assertEqual(main(args), 1)
            self.assertIn("import failed:", stderr.getvalue())
            self.assertIn("missing.vdata", stderr.getvalue())

            (out / "deadlock-v1.json").write_text("{not json", encoding="utf-8")
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                self.assertEqual(main(_cli_args(out)), 1)
            self.assertIn("import failed:", stderr.getvalue())

    @skipUnless(JUST and (REPO_ROOT / "justfile").is_file(), "needs just on the host")
    def test_just_recipe_resolves_paths_from_invocation_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            for source in (VDATA, NAMES, STEAM_INF):
                (cwd / source.name).write_bytes(source.read_bytes())
            result = subprocess.run(
                [
                    str(JUST),
                    "--justfile",
                    str(REPO_ROOT / "justfile"),
                    "py::import-deadlock-catalog",
                    "--vdata",
                    VDATA.name,
                    "--names",
                    NAMES.name,
                    "--steam-inf",
                    STEAM_INF.name,
                    "--commit",
                    COMMIT,
                    "--retrieved-at",
                    "2026-12-10",
                    "--out-dir",
                    "out",
                ],
                cwd=cwd,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((cwd / "out" / "deadlock-v1.json").is_file())
            self.assertFalse((REPO_ROOT / "just" / "out").exists())

    def test_cli_runs_isolated_from_any_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            for source in (VDATA, NAMES, STEAM_INF):
                (cwd / source.name).write_bytes(source.read_bytes())
            args = [
                "--vdata",
                VDATA.name,
                "--names",
                NAMES.name,
                "--steam-inf",
                STEAM_INF.name,
                "--commit",
                COMMIT,
                "--retrieved-at",
                "2026-12-10",
                "--out-dir",
                "out",
            ]
            result = subprocess.run(
                [sys.executable, "-I", str(MODULE), *args],
                cwd=cwd,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            catalog = json.loads(
                (cwd / "out" / "deadlock-v1.json").read_text(encoding="utf-8")
            )
            self.assertEqual([h["slug"] for h in catalog["heroes"]], ["alpha"])
            check = subprocess.run(
                [sys.executable, "-I", str(MODULE), *args, "--check"],
                cwd=cwd,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(check.returncode, 0, check.stderr)

    def test_default_out_dir_is_absolute_imports_dir(self) -> None:
        self.assertTrue(import_deadlock.DEFAULT_OUT_DIR.is_absolute())
        self.assertEqual(
            import_deadlock.DEFAULT_OUT_DIR,
            Path(import_deadlock.BACKEND_DIR) / "draft/catalogs/data/imports",
        )

    def test_default_paths_target_the_loaded_catalog_and_imports_manifest(
        self,
    ) -> None:
        self.assertEqual(
            import_deadlock.output_paths(None, None),
            (PROMOTED_CATALOG.resolve(), MANIFEST.resolve()),
        )
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            self.assertEqual(
                import_deadlock.output_paths(out, None),
                (out.resolve() / "deadlock-v1.json", out.resolve() / MANIFEST.name),
            )
            self.assertEqual(
                import_deadlock.output_paths(out, out / "cat")[0],
                (out / "cat").resolve() / "deadlock-v1.json",
            )


class CommittedEvidenceTests(SimpleTestCase):
    def test_committed_manifest_matches_loaded_catalog(self) -> None:
        catalog = _committed_catalog()
        manifest = _committed_manifest()
        self.assertEqual(manifest["normalized_digest"], catalog["digest"])
        vdata = next(
            f for f in manifest["files"] if f["path"] == import_deadlock.VDATA_PATH
        )
        self.assertEqual(vdata["sha256"], catalog["source_digest"])
        verification = manifest["verification"]
        self.assertIsInstance(verification, dict)
        self.assertLessEqual(
            {"command", "date", "importer_version", "files"}, verification.keys()
        )
        self.assertEqual(verification["result"], "match")
        self.assertEqual(verification["files"], manifest["files"])
        self.assertEqual(
            verification["importer_version"], import_deadlock.IMPORTER_VERSION
        )
        self.assertTrue(catalog["catalog_verified"])

    def test_source_extracts_match_their_citations(self) -> None:
        provenance = _deadlock_provenance()
        extracts = sorted(SOURCES.glob("*.txt"))
        self.assertTrue(extracts)
        cited: set[str] = set()
        for path in extracts:
            header = _extract_header(path)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            matching = [
                p
                for p in provenance
                if (p["source_url"], p["section"])
                == (header["Source"], header["Section"])
            ]
            self.assertTrue(matching, path.name)
            for record in matching:
                self.assertEqual(record["source_digest"], digest, record["id"])
                cited.add(record["id"])
        for record in provenance:
            if record["verified"]:
                self.assertIn(record["id"], cited)

    def test_source_extract_format(self) -> None:
        for path in sorted(SOURCES.glob("*.txt")):
            raw = path.read_bytes()
            text = raw.decode("utf-8")
            self.assertNotIn(b"\r", raw, path.name)
            self.assertTrue(text.endswith("\n"), path.name)
            self.assertFalse(text.endswith("\n\n"), path.name)
            self.assertNotIn("  ", text, path.name)
            self.assertEqual(tuple(_extract_header(path))[:3], HEADER_KEYS, path.name)
            for line in text.splitlines():
                self.assertTrue(line, path.name)
                self.assertEqual(line, line.strip(), path.name)

    def test_in_development_heroes_excluded_without_citation(self) -> None:
        manifest = _committed_manifest()
        self.assertEqual(manifest["include_in_development"], [])
        excluded = {e["id"]: e["reason"] for e in manifest["excluded"]}
        self.assertEqual(excluded[86], "in_development")
        self.assertEqual(excluded[88], "in_development")
        self.assertEqual(excluded[55], "debug_only")
        ids = {h["id"] for h in _committed_catalog()["heroes"]}
        self.assertFalse(ids & excluded.keys())
        self.assertEqual(len(ids), 42)

    def test_catalog_has_no_image_fields_and_records_asset_host(self) -> None:
        catalog = _committed_catalog()
        self.assertIn("assets-bucket.deadlock-api.com", catalog["asset_terms"])
        self.assertIn("hosts and vendors no art", catalog["asset_terms"])
        self.assertIn("Steam Subscriber Agreement", catalog["data_terms"])
        for hero in catalog["heroes"]:
            self.assertEqual(set(hero), {"id", "slug", "name"})

    def test_catalog_is_committed_once(self) -> None:
        self.assertNotEqual(PROMOTED_CATALOG.is_file(), IMPORTED_CATALOG.is_file())

    @skipIf(PROMOTED_CATALOG.is_file(), "Catalog promoted into the registry.")
    def test_gated_catalog_is_not_loaded(self) -> None:
        self.assertEqual(get_registry().options(DEADLOCK_GAME_TYPE).catalogs, ())
