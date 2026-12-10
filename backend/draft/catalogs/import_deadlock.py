"""Build the Deadlock hero catalog and its manifest from pinned local game files.

Offline: the operator downloads heroes.vdata, the English hero-name localization
and steam.inf at a pinned GameTracking-Deadlock commit and passes their paths.
`just py::import-deadlock-catalog [--check]` wraps this.
"""

import argparse
import difflib
import hashlib
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    # `python -I` leaves the script's directory off sys.path.
    sys.path.append(str(BACKEND_DIR))

from draft.catalogs.schemas import CatalogRecord  # noqa: E402
from draft.catalogs.validation import canonical_digest  # noqa: E402

ExcludedReason = Literal["debug_only", "disabled", "not_released", "in_development"]
Scalar = str | int | bool
KV3Value = Scalar | float | None | list["KV3Value"] | dict[str, "KV3Value"]
KV1Value = str | dict[str, "KV1Value"]

IMPORTER_VERSION = "1"
DEFAULT_CATALOG_DIR = BACKEND_DIR / "draft/catalogs/data"
DEFAULT_OUT_DIR = DEFAULT_CATALOG_DIR / "imports"
CATALOG_FILE = "deadlock-v1.json"
MANIFEST_FILE = "deadlock-v1.manifest.json"
SOURCE_REPO = "https://github.com/SteamDatabase/GameTracking-Deadlock"
VDATA_PATH = "game/citadel/pak01_dir/scripts/heroes.vdata"
NAMES_PATH = (
    "game/citadel/resource/localization/citadel_gc_hero_names/"
    "citadel_gc_hero_names_english.txt"
)
STEAM_INF_PATH = "game/citadel/steam.inf"
RELEASE_STATE = "EHeroDevState_Release"
DEBUG_ONLY_STATE = "EHeroDevState_DebugOnly"
HERO_FIELDS: dict[str, type] = {
    "m_HeroID": int,
    "m_eHeroDevelopmentState": str,
    "m_bDisabled": bool,
    "m_bInDevelopment": bool,
    "_not_pickable": int,
}
INHERITED_FIELDS = ("m_eHeroDevelopmentState", "m_bDisabled", "m_bInDevelopment")
EDITORIAL_DEFAULTS: dict[str, object] = {
    "eligibility_policy": (
        "Released heroes (EHeroDevState_Release), excluding heroes flagged "
        "m_bInDevelopment. Debug-only, disabled and unreleased heroes are excluded."
    ),
    "data_terms": "Terms references not yet recorded.",
    "asset_terms": (
        "No Deadlock hero images are hosted, vendored or linked. "
        "Presentation is text-only."
    ),
    "catalog_verified": False,
    "eligibility_verified": False,
    "terms_verified": False,
}
CHECKED_CATALOG_FIELDS = ("heroes", "digest", "build", "source_url", "source_digest")
CHECKED_MANIFEST_FIELDS = (
    "source_repo",
    "source_commit",
    "files",
    "steam_inf",
    "normalized_digest",
    "importer_version",
    "excluded",
    "templates",
    "include_in_development",
)


class ImportFormatError(ValueError):
    pass


_KV3_TOKEN = re.compile(
    r"""
    (?P<ws>\s+)
    | (?P<comment>//[^\n]*|/\*.*?\*/|<!--.*?-->)
    | (?P<triple>\"\"\"\n?.*?\"\"\")
    | (?P<prefixed>[A-Za-z_][A-Za-z0-9_]*:"(?:[^"\\\n]|\\.)*")
    | (?P<string>"(?:[^"\\\n]|\\.)*")
    | (?P<punct>[{}\[\]=,])
    | (?P<word>[A-Za-z0-9_.+\-]+)
    """,
    re.VERBOSE | re.DOTALL,
)
_NUMBER = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")
_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _tokens(text: str, pattern: re.Pattern[str]) -> list[tuple[str, str, int]]:
    out: list[tuple[str, str, int]] = []
    pos = 0
    while pos < len(text):
        match = pattern.match(text, pos)
        if match is None:
            raise ImportFormatError(f"unexpected character {text[pos]!r} at {pos}")
        kind = match.lastgroup or ""
        if kind not in ("ws", "comment"):
            out.append((kind, match.group(), pos))
        pos = match.end()
    return out


def _unquote(raw: str) -> str:
    return re.sub(r"\\(.)", r"\1", raw[1:-1])


class _KV3Parser:
    def __init__(self, text: str) -> None:
        self.tokens = _tokens(text, _KV3_TOKEN)
        self.index = 0

    def _peek(self) -> tuple[str, str, int] | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def _next(self) -> tuple[str, str, int]:
        token = self._peek()
        if token is None:
            raise ImportFormatError("unexpected end of input")
        self.index += 1
        return token

    def _expect(self, value: str) -> None:
        kind, text, pos = self._next()
        if kind != "punct" or text != value:
            raise ImportFormatError(f"expected {value!r} at {pos}, got {text!r}")

    def _key(self) -> str:
        kind, text, pos = self._next()
        if kind == "string":
            return _unquote(text)
        if kind == "word" and _KEY.match(text):
            return text
        raise ImportFormatError(f"invalid key {text!r} at {pos}")

    def object_body(self) -> dict[str, KV3Value]:
        result: dict[str, KV3Value] = {}
        while True:
            token = self._peek()
            if token is None:
                raise ImportFormatError("unterminated block")
            if token[0] == "punct" and token[1] == "}":
                self.index += 1
                return result
            key = self._key()
            self._expect("=")
            if key in result:
                raise ImportFormatError(f"duplicate key {key!r} at {token[2]}")
            result[key] = self.value()

    def value(self) -> KV3Value:
        kind, text, pos = self._next()
        if kind == "punct" and text == "{":
            return self.object_body()
        if kind == "punct" and text == "[":
            items: list[KV3Value] = []
            while True:
                token = self._peek()
                if token is not None and token[0] == "punct" and token[1] == "]":
                    self.index += 1
                    return items
                items.append(self.value())
                token = self._peek()
                if token is not None and token[0] == "punct" and token[1] == ",":
                    self.index += 1
        if kind == "string":
            return _unquote(text)
        if kind in ("prefixed", "triple"):
            return text
        if kind == "word":
            if text in ("true", "false"):
                return text == "true"
            if text == "null":
                return None
            if _NUMBER.match(text):
                number = float(text)
                return int(text) if re.match(r"^[+-]?\d+$", text) else number
            return text
        raise ImportFormatError(f"unexpected {text!r} at {pos}")

    def document(self) -> dict[str, KV3Value]:
        self._expect("{")
        root = self.object_body()
        token = self._peek()
        if token is not None:
            raise ImportFormatError(f"trailing content {token[1]!r} at {token[2]}")
        return root


def _scalar(key: str, name: str, value: KV3Value, expected: type) -> Scalar:
    if type(value) is not expected or not isinstance(value, str | int | bool):
        raise ImportFormatError(f"{key}.{name} is not {expected.__name__}")
    return value


def _resolve_inherited(
    key: str,
    own: Mapping[str, dict[str, Scalar]],
    bases: Mapping[str, str],
) -> dict[str, Scalar]:
    """Fill the state flags from the `_base` chain; m_HeroID is never inherited."""
    fields = dict(own[key])
    chain = [key]
    current = key
    while current in bases:
        current = bases[current]
        if current not in own:
            raise ImportFormatError(
                f"{chain[-1]}._base {current!r} is not a hero block"
            )
        if current in chain:
            raise ImportFormatError(f"_base cycle: {' -> '.join([*chain, current])}")
        chain.append(current)
        for name in INHERITED_FIELDS:
            if name not in fields and name in own[current]:
                fields[name] = own[current][name]
    return fields


def parse_kv3_heroes(text: str) -> dict[str, dict[str, Scalar]]:
    root = _KV3Parser(text).document()
    own: dict[str, dict[str, Scalar]] = {}
    bases: dict[str, str] = {}
    for key, block in root.items():
        if key == "generic_data_type" and isinstance(block, str):
            continue
        if not key.startswith("hero_") or not isinstance(block, dict):
            raise ImportFormatError(f"unknown top-level entry {key!r}")
        own[key] = {
            name: _scalar(key, name, block[name], expected)
            for name, expected in HERO_FIELDS.items()
            if name in block
        }
        if "_base" in block:
            base = block["_base"]
            if not isinstance(base, str):
                raise ImportFormatError(f"{key}._base is not str")
            bases[key] = base
    return {key: _resolve_inherited(key, own, bases) for key in own}


_KV1_TOKEN = re.compile(
    r"""
    (?P<ws>\s+)
    | (?P<comment>//[^\n]*)
    | (?P<string>"(?:[^"\\]|\\.)*")
    | (?P<punct>[{}])
    """,
    re.VERBOSE,
)


def parse_localization(text: str) -> dict[str, str]:
    tokens = _tokens(text.lstrip("﻿"), _KV1_TOKEN)
    index = 0

    def block() -> dict[str, KV1Value]:
        nonlocal index
        result: dict[str, KV1Value] = {}
        while index < len(tokens):
            kind, raw, pos = tokens[index]
            index += 1
            if kind == "punct" and raw == "}":
                return result
            if kind != "string" or index >= len(tokens):
                raise ImportFormatError(f"invalid localization entry at {pos}")
            key = _unquote(raw)
            kind, raw, pos = tokens[index]
            index += 1
            if kind == "string":
                result[key] = _unquote(raw)
            elif raw == "{":
                result[key] = block()
            else:
                raise ImportFormatError(f"invalid localization value at {pos}")
        raise ImportFormatError("unterminated localization block")

    tokens.append(("punct", "}", len(text)))
    root = block()
    if index != len(tokens):
        raise ImportFormatError("trailing localization content")
    lang = root.get("lang")
    entries = lang.get("Tokens") if isinstance(lang, dict) else None
    if not isinstance(entries, dict) or any(
        not isinstance(v, str) for v in entries.values()
    ):
        raise ImportFormatError("localization has no flat lang.Tokens block")
    return {k: v for k, v in entries.items() if isinstance(v, str)}


def parse_steam_inf(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        key, sep, value = line.partition("=")
        if not sep or not _KEY.match(key.strip()):
            raise ImportFormatError(f"steam.inf line {number} is not Key=Value")
        fields[key.strip()] = value.strip()
    return fields


def _git_blob_id(content: bytes) -> str:
    return hashlib.sha1(
        b"blob %d\0" % len(content) + content, usedforsecurity=False
    ).hexdigest()


def _file_record(path: str, content: bytes) -> dict[str, object]:
    return {
        "path": path,
        "git_blob_id": _git_blob_id(content),
        "size": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    }


def _excluded_reason(fields: Mapping[str, Scalar]) -> ExcludedReason | None:
    state = fields.get("m_eHeroDevelopmentState")
    if state == DEBUG_ONLY_STATE:
        return "debug_only"
    if fields.get("m_bDisabled") is True:
        return "disabled"
    if state != RELEASE_STATE:
        return "not_released"
    if fields.get("m_bInDevelopment") is True:
        return "in_development"
    return None


def _include_in_development(editorial: Mapping[str, object]) -> tuple[int, ...]:
    value = editorial.get("include_in_development", ())
    if not isinstance(value, list | tuple) or any(
        type(item) is not int for item in value
    ):
        raise ImportFormatError("include_in_development must be a list of hero IDs")
    return tuple(value)


def _notes(editorial: Mapping[str, object]) -> list[str]:
    value = editorial.get("notes", ())
    if not isinstance(value, list | tuple) or any(
        not isinstance(item, str) for item in value
    ):
        raise ImportFormatError("notes must be a list of strings")
    return list(value)


def _by_id(entry: Mapping[str, object]) -> int:
    hero_id = entry["id"]
    if not isinstance(hero_id, int):
        raise ImportFormatError(f"non-integer hero id {hero_id!r}")
    return hero_id


def _decode(content: bytes, label: str) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportFormatError(f"{label} is not UTF-8") from exc


def _current_verification(
    editorial: Mapping[str, object],
    files: list[dict[str, object]],
    commit: str,
    digest: str,
) -> Mapping[str, object] | None:
    """Keep the --check record only while it describes exactly these inputs."""
    record = editorial.get("verification")
    if not isinstance(record, Mapping) or record.get("result") != "match":
        return None
    if record.get("files") != files:
        return None
    expected = {
        "source_commit": commit,
        "normalized_digest": digest,
        "importer_version": IMPORTER_VERSION,
    }
    for key, value in expected.items():
        for source in (editorial, record):
            if key in source and source[key] != value:
                return None
    return record


def build_catalog(
    *,
    vdata: bytes,
    names: bytes,
    steam_inf: bytes,
    commit: str,
    retrieved_at: str,
    editorial: Mapping[str, object],
) -> tuple[dict[str, object], dict[str, object]]:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ImportFormatError("commit must be a 40-character hex SHA")
    hero_blocks = parse_kv3_heroes(_decode(vdata, "heroes.vdata"))
    localized = parse_localization(_decode(names, "localization"))
    inf = parse_steam_inf(_decode(steam_inf, "steam.inf"))
    missing = [
        k for k in ("ClientVersion", "SourceRevision", "VersionDate") if k not in inf
    ]
    if missing:
        raise ImportFormatError(f"steam.inf is missing {', '.join(missing)}")
    include = _include_in_development(editorial)

    heroes: list[dict[str, object]] = []
    excluded: list[dict[str, object]] = []
    templates: list[str] = []
    seen: set[int] = set()
    overridden: set[int] = set()
    for class_name, fields in hero_blocks.items():
        if "_not_pickable" in fields:
            templates.append(class_name)
            continue
        hero_id = fields.get("m_HeroID")
        if type(hero_id) is not int:
            raise ImportFormatError(f"{class_name} has no integer m_HeroID")
        if hero_id in seen:
            raise ImportFormatError(f"duplicate m_HeroID {hero_id}")
        seen.add(hero_id)
        reason = _excluded_reason(fields)
        if reason == "in_development" and hero_id in include:
            overridden.add(hero_id)
            reason = None
        if reason is not None:
            excluded.append({"id": hero_id, "class_name": class_name, "reason": reason})
            continue
        name = localized.get(f"{class_name}:n")
        if not name:
            raise ImportFormatError(f"no localized name for {class_name}")
        heroes.append(
            {"id": hero_id, "slug": class_name.removeprefix("hero_"), "name": name}
        )
    for hero_id in include:
        if hero_id not in overridden:
            raise ImportFormatError(
                f"include_in_development {hero_id} is not an in-development hero"
            )
    heroes.sort(key=_by_id)
    excluded.sort(key=_by_id)

    digest = canonical_digest(heroes)
    files = [
        _file_record(VDATA_PATH, vdata),
        _file_record(NAMES_PATH, names),
        _file_record(STEAM_INF_PATH, steam_inf),
    ]
    verification = _current_verification(editorial, files, commit, digest)
    catalog: dict[str, object] = {
        "key": "deadlock",
        "version": "1",
        "game_type": 2,
        "digest": digest,
        "build": (
            f"{inf['ClientVersion']} (SourceRevision {inf['SourceRevision']}, "
            f"VersionDate {inf['VersionDate']})"
        ),
        "source_url": f"{SOURCE_REPO}/blob/{commit}/{VDATA_PATH}",
        "retrieved_at": retrieved_at,
        "source_digest": hashlib.sha256(vdata).hexdigest(),
        **{k: editorial.get(k, v) for k, v in EDITORIAL_DEFAULTS.items()},
        "catalog_verified": verification is not None
        and editorial.get("catalog_verified") is True,
        "heroes": heroes,
    }
    try:
        CatalogRecord.model_validate(catalog)
    except ValidationError as exc:
        raise ImportFormatError(f"catalog does not validate: {exc}") from exc
    manifest: dict[str, object] = {
        "source_repo": SOURCE_REPO,
        "source_commit": commit,
        "files": files,
        "steam_inf": inf,
        "normalized_digest": digest,
        "importer_version": IMPORTER_VERSION,
        "excluded": excluded,
        "templates": sorted(templates),
        "include_in_development": sorted(include),
        "notes": _notes(editorial),
        "verification": verification,
    }
    return catalog, manifest


def _read(path: Path) -> bytes:
    resolved = path.resolve()
    try:
        return resolved.read_bytes()
    except OSError as exc:
        raise ImportFormatError(f"{resolved}: {exc.strerror or exc}") from exc


def _load(path: Path) -> dict[str, object] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(_read(path).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ImportFormatError(f"{path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ImportFormatError(f"{path} is not a JSON object")
    return data


def _editorial(
    catalog: Mapping[str, object] | None, manifest: Mapping[str, object] | None
) -> dict[str, object]:
    editorial: dict[str, object] = {}
    if catalog is not None:
        editorial |= {k: catalog[k] for k in EDITORIAL_DEFAULTS if k in catalog}
    if manifest is not None:
        for key in (
            "include_in_development",
            "notes",
            "verification",
            "source_commit",
            "normalized_digest",
        ):
            if key in manifest:
                editorial[key] = manifest[key]
    return editorial


def _dump(value: object) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def _diff(label: str, committed: object, computed: object) -> list[str]:
    return list(
        difflib.unified_diff(
            _dump(committed).splitlines(),
            _dump(computed).splitlines(),
            f"committed {label}",
            f"computed {label}",
            lineterm="",
        )
    )


def _check(
    catalog_path: Path,
    manifest_path: Path,
    catalog: Mapping[str, object],
    manifest: Mapping[str, object],
    committed_catalog: Mapping[str, object] | None,
    committed_manifest: Mapping[str, object] | None,
) -> int:
    if committed_catalog is None or committed_manifest is None:
        print(f"missing {catalog_path} or {manifest_path}", file=sys.stderr)
        return 1
    lines: list[str] = []
    for label, fields, committed, computed in (
        (CATALOG_FILE, CHECKED_CATALOG_FIELDS, committed_catalog, catalog),
        (MANIFEST_FILE, CHECKED_MANIFEST_FIELDS, committed_manifest, manifest),
    ):
        for field in fields:
            lines += _diff(f"{label}:{field}", committed.get(field), computed[field])
    if lines:
        print("\n".join(lines), file=sys.stderr)
        return 1
    print(f"{CATALOG_FILE} and {MANIFEST_FILE} match the pinned sources")
    return 0


def output_paths(out_dir: Path | None, catalog_dir: Path | None) -> tuple[Path, Path]:
    """The catalog defaults to the registry data dir; --out-dir moves both files."""
    manifest_dir = out_dir or DEFAULT_OUT_DIR
    catalog_dir = catalog_dir or out_dir or DEFAULT_CATALOG_DIR
    return (
        catalog_dir.resolve() / CATALOG_FILE,
        manifest_dir.resolve() / MANIFEST_FILE,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vdata", required=True, type=Path)
    parser.add_argument("--names", required=True, type=Path)
    parser.add_argument("--steam-inf", required=True, type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--retrieved-at", required=True)
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("--catalog-dir", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    catalog_path, manifest_path = output_paths(args.out_dir, args.catalog_dir)
    try:
        committed_catalog = _load(catalog_path)
        committed_manifest = _load(manifest_path)
        catalog, manifest = build_catalog(
            vdata=_read(args.vdata),
            names=_read(args.names),
            steam_inf=_read(args.steam_inf),
            commit=args.commit,
            retrieved_at=args.retrieved_at,
            editorial=_editorial(committed_catalog, committed_manifest),
        )
    except ImportFormatError as exc:
        print(f"import failed: {exc}", file=sys.stderr)
        return 1
    if args.check:
        return _check(
            catalog_path,
            manifest_path,
            catalog,
            manifest,
            committed_catalog,
            committed_manifest,
        )
    was_verified = bool(
        (committed_manifest or {}).get("verification")
        or (committed_catalog or {}).get("catalog_verified")
    )
    if was_verified and manifest["verification"] is None:
        print(
            "inputs changed since the recorded --check: verification cleared and "
            "catalog_verified set to false; run --check and record it again",
            file=sys.stderr,
        )
    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    catalog_path.write_text(_dump(catalog), encoding="utf-8")
    manifest_path.write_text(_dump(manifest), encoding="utf-8")
    print(f"wrote {catalog_path} and {manifest_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
