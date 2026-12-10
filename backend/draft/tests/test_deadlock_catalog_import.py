import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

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

FIXTURES = Path(__file__).resolve().parent / "data" / "deadlock"
VDATA = FIXTURES / "heroes.vdata"
NAMES = FIXTURES / "citadel_gc_hero_names_english.txt"
STEAM_INF = FIXTURES / "steam.inf"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
MODULE = Path(import_deadlock.__file__).resolve()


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
            ],
        )

    def test_include_in_development_override(self) -> None:
        catalog, manifest = _build({"include_in_development": (86,)})
        self.assertEqual([h["id"] for h in catalog["heroes"]], [1, 86])
        self.assertNotIn(86, [e["id"] for e in manifest["excluded"]])
        self.assertEqual(manifest["include_in_development"], [86])

    def test_include_in_development_rejects_other_heroes(self) -> None:
        for hero_id in (1, 56, 999):
            with self.subTest(hero_id=hero_id), self.assertRaises(ImportFormatError):
                _build({"include_in_development": (hero_id,)})

    def test_editorial_fields_carry_over(self) -> None:
        catalog, _ = _build(
            {
                "eligibility_policy": "Policy.",
                "data_terms": "Terms.",
                "asset_terms": "No Deadlock hero images are hosted.",
                "catalog_verified": True,
                "eligibility_verified": True,
                "terms_verified": False,
            }
        )
        self.assertEqual(catalog["eligibility_policy"], "Policy.")
        self.assertEqual(catalog["data_terms"], "Terms.")
        self.assertTrue(catalog["catalog_verified"])
        self.assertFalse(catalog["terms_verified"])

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
            manifest["verification"] = {"result": "match"}
            manifest["include_in_development"] = [86]
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertEqual(main(_cli_args(out)), 0)
            catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(catalog["data_terms"], "Cited terms.")
            self.assertTrue(catalog["catalog_verified"])
            self.assertEqual([h["id"] for h in catalog["heroes"]], [1, 86])
            self.assertEqual(manifest["notes"], ["Spot-checked."])
            self.assertEqual(manifest["verification"], {"result": "match"})
            self.assertEqual(main([*_cli_args(out), "--check"]), 0)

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
