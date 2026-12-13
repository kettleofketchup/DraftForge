import json
from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from types import MappingProxyType

from pydantic import BaseModel, ValidationError

from .schemas import (
    ArchiveGame,
    Blocker,
    CandidateRecord,
    CatalogRecord,
    DraftConfiguration,
    OrderRecord,
    PresetRecord,
    PresetSelection,
    PresetSequenceSource,
    ProvenanceRecord,
    SupportedOptions,
    SupportedPreset,
)
from .validation import ConfigurationError, canonical_digest

DATA_DIR = Path(__file__).with_name("data")
DOTA_GAME_TYPE = 1
SUPPORTED_GAME_TYPES = frozenset({1, 2})


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _revalidate[T: BaseModel](record: T) -> T:
    try:
        return type(record).model_validate(record.model_dump())
    except ValidationError as exc:
        raise ConfigurationError(
            "invalid_registry", f"Invalid {type(record).__name__}."
        ) from exc


def _unique[T, K: Hashable](
    records: tuple[T, ...], key: Callable[[T], K], label: str
) -> dict[K, T]:
    indexed: dict[K, T] = {}
    for record in records:
        identity = key(record)
        if identity in indexed:
            raise ConfigurationError(
                "invalid_registry", f"Duplicate {label} identity {identity}."
            )
        indexed[identity] = record
    return indexed


@dataclass(frozen=True, slots=True)
class CatalogRegistry:
    catalogs: tuple[CatalogRecord, ...]
    orders: tuple[OrderRecord, ...]
    presets: tuple[PresetRecord, ...]
    provenance: tuple[ProvenanceRecord, ...]
    current_default: PresetSelection
    blockers: tuple[Blocker, ...] = ()
    candidates: tuple[CandidateRecord, ...] = ()
    _catalogs: Mapping[tuple[int, str, str], CatalogRecord] = field(
        init=False, repr=False, compare=False
    )
    _orders: Mapping[tuple[str, str], OrderRecord] = field(
        init=False, repr=False, compare=False
    )
    _presets: Mapping[tuple[str, str], PresetRecord] = field(
        init=False, repr=False, compare=False
    )
    _provenance: Mapping[str, ProvenanceRecord] = field(
        init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        for name in (
            "catalogs",
            "orders",
            "presets",
            "provenance",
            "blockers",
            "candidates",
        ):
            object.__setattr__(
                self, name, tuple(_revalidate(r) for r in getattr(self, name))
            )
        object.__setattr__(self, "current_default", _revalidate(self.current_default))
        catalogs = _unique(
            self.catalogs, lambda c: (c.game_type, c.key, c.version), "catalog"
        )
        orders = _unique(self.orders, lambda o: (o.key, o.version), "order")
        presets = _unique(self.presets, lambda p: (p.key, p.version), "preset")
        provenance = _unique(self.provenance, lambda p: p.id, "provenance")
        object.__setattr__(self, "_catalogs", MappingProxyType(catalogs))
        object.__setattr__(self, "_orders", MappingProxyType(orders))
        object.__setattr__(self, "_presets", MappingProxyType(presets))
        object.__setattr__(self, "_provenance", MappingProxyType(provenance))
        _unique(self.blockers, lambda b: (b.game_type, b.code), "blocker")
        self._check_catalogs()
        self._check_orders()
        self._check_presets()
        self._check_candidates()
        default = self._preset(self.current_default)
        if not default.active or self._catalog_for(default).game_type != DOTA_GAME_TYPE:
            raise ConfigurationError(
                "invalid_registry", "Current default must be an active Dota preset."
            )

    def _check_catalogs(self) -> None:
        lineages: dict[tuple[int, str], dict[int, str]] = {}
        for catalog in self.catalogs:
            if catalog.digest != canonical_digest(
                [h.model_dump(mode="json") for h in catalog.heroes]
            ):
                raise ConfigurationError(
                    "invalid_registry",
                    f"Catalog {catalog.key}@{catalog.version} digest mismatch.",
                )
            slugs = lineages.setdefault((catalog.game_type, catalog.key), {})
            for hero in catalog.heroes:
                if slugs.setdefault(hero.id, hero.slug) != hero.slug:
                    raise ConfigurationError(
                        "invalid_registry",
                        f"Catalog {catalog.key} reuses hero ID {hero.id}.",
                    )

    def _check_orders(self) -> None:
        for order in self.orders + tuple(c.order for c in self.candidates):
            if order.sequence_digest != canonical_digest(
                [s.model_dump(mode="json") for s in order.sequence]
            ):
                raise ConfigurationError(
                    "invalid_registry",
                    f"Order {order.key}@{order.version} digest mismatch.",
                )

    def _check_presets(self) -> None:
        for preset in self.presets:
            catalog = self._catalog_for(preset)
            order = self._orders.get((preset.order_key, preset.order_version))
            if order is None or order.game_type != catalog.game_type:
                raise ConfigurationError(
                    "invalid_registry", f"Preset {preset.key} has no matching order."
                )
            if not (
                catalog.catalog_verified
                and catalog.eligibility_verified
                and catalog.terms_verified
            ):
                raise ConfigurationError(
                    "invalid_registry",
                    f"Preset {preset.key} catalog is not release-ready.",
                )
            if self.release_blockers(catalog.game_type):
                raise ConfigurationError(
                    "invalid_registry",
                    f"Preset {preset.key} has open release blockers.",
                )
            catalog_ids = {hero.id for hero in catalog.heroes}
            if (
                len(set(preset.eligible_hero_ids)) != len(preset.eligible_hero_ids)
                or not set(preset.eligible_hero_ids) <= catalog_ids
            ):
                raise ConfigurationError(
                    "invalid_registry",
                    f"Preset {preset.key} pool is not a distinct catalog subset.",
                )
            if len(preset.eligible_hero_ids) < len(order.sequence):
                raise ConfigurationError(
                    "invalid_registry",
                    f"Preset {preset.key} lacks heroes for every action.",
                )
            for source_id in preset.provenance_ids:
                source = self._provenance.get(source_id)
                if (
                    source is None
                    or not source.verified
                    or source.source_digest is None
                    or (source.order_key, source.order_version)
                    != (order.key, order.version)
                ):
                    raise ConfigurationError(
                        "invalid_registry",
                        f"Preset {preset.key} provenance is not verified.",
                    )
            successor = preset.successor
            if preset.active and successor is not None:
                raise ConfigurationError(
                    "invalid_registry",
                    f"Active preset {preset.key} cannot have a successor.",
                )
            if successor is not None:
                target = self._presets.get(
                    (successor.preset_key, successor.preset_version)
                )
                if (
                    target is None
                    or successor.preset_key != preset.key
                    or _version_key(successor.preset_version)
                    <= _version_key(preset.version)
                ):
                    raise ConfigurationError(
                        "invalid_registry",
                        f"Preset {preset.key} has an invalid successor.",
                    )
                if (self._catalog_for(target).game_type, target.catalog_key) != (
                    catalog.game_type,
                    catalog.key,
                ):
                    raise ConfigurationError(
                        "invalid_registry",
                        f"Preset {preset.key} successor changes lineage.",
                    )
            self._snapshot(preset)

    def _check_candidates(self) -> None:
        keys = {preset.key for preset in self.presets}
        for candidate in self.candidates:
            if (
                candidate.order.key in keys
                or (candidate.order.key, candidate.order.version) in self._orders
            ):
                raise ConfigurationError(
                    "invalid_registry",
                    "Candidate orders must stay outside the executable registry.",
                )
            for source in candidate.provenance:
                if (source.order_key, source.order_version) != (
                    candidate.order.key,
                    candidate.order.version,
                ):
                    raise ConfigurationError(
                        "invalid_registry",
                        "Candidate provenance must reference its order.",
                    )

    def _catalog_for(self, preset: PresetRecord) -> CatalogRecord:
        matches = [
            c
            for c in self.catalogs
            if (c.key, c.version) == (preset.catalog_key, preset.catalog_version)
        ]
        if len(matches) != 1:
            raise ConfigurationError(
                "invalid_registry",
                f"Preset {preset.key} catalog is missing or ambiguous.",
            )
        return matches[0]

    def _preset(self, selection: PresetSelection) -> PresetRecord:
        preset = self._presets.get((selection.preset_key, selection.preset_version))
        if preset is not None:
            return preset
        if any(c.order.key == selection.preset_key for c in self.candidates):
            raise ConfigurationError(
                "hero_draft_preset_unavailable",
                "This draft order is not an enabled supported preset.",
            )
        raise ConfigurationError(
            "hero_draft_preset_unknown", "Unknown hero-draft preset."
        )

    def _snapshot(self, preset: PresetRecord) -> DraftConfiguration:
        catalog = self._catalog_for(preset)
        order = self._orders[(preset.order_key, preset.order_version)]
        try:
            return DraftConfiguration(
                game_type=catalog.game_type,
                catalog_key=catalog.key,
                catalog_version=catalog.version,
                catalog_digest=catalog.digest,
                pool_digest=canonical_digest(list(preset.eligible_hero_ids)),
                eligible_hero_ids=preset.eligible_hero_ids,
                sequence_source=PresetSequenceSource(
                    key=preset.key, version=preset.version
                ),
                sequence_digest=order.sequence_digest,
                team_size=order.team_size,
                sequence=order.sequence,
                provenance_ids=preset.provenance_ids,
                side_labels=preset.side_labels,
            )
        except ValidationError as exc:
            raise ConfigurationError(
                "invalid_registry", f"Preset {preset.key} cannot form a draft."
            ) from exc

    def resolve(self, selection: PresetSelection) -> DraftConfiguration:
        preset = self._preset(selection)
        while preset.successor is not None:
            preset = self._preset(preset.successor)
        if not preset.active:
            raise ConfigurationError(
                "hero_draft_preset_stale", "This hero-draft preset was withdrawn."
            )
        return self._snapshot(preset)

    def default_dota(self) -> DraftConfiguration:
        return self.resolve(self.current_default)

    def recognize(self, snapshot: DraftConfiguration) -> DraftConfiguration:
        preset = self._presets.get(
            (snapshot.sequence_source.key, snapshot.sequence_source.version)
        )
        if preset is None or self._snapshot(preset) != snapshot:
            raise ConfigurationError(
                "unknown_configuration",
                "Draft configuration is not a recognized snapshot.",
            )
        return snapshot

    def release_blockers(self, game_type: int) -> tuple[Blocker, ...]:
        return tuple(
            b for b in self.blockers if b.game_type == game_type and b.kind == "release"
        )

    def _supported(self, preset: PresetRecord) -> SupportedPreset:
        order = self._orders[(preset.order_key, preset.order_version)]
        return SupportedPreset(
            key=preset.key,
            version=preset.version,
            catalog_key=preset.catalog_key,
            catalog_version=preset.catalog_version,
            sequence_digest=order.sequence_digest,
            team_size=order.team_size,
            action_count=len(order.sequence),
            provenance=tuple(self._provenance[i] for i in preset.provenance_ids),
            side_labels=preset.side_labels,
            eligible_count=len(preset.eligible_hero_ids),
        )

    def options(self, game_type: int) -> SupportedOptions:
        if type(game_type) is not int or game_type not in SUPPORTED_GAME_TYPES:
            blockers = (
                Blocker(
                    game_type=game_type if type(game_type) is int else 0,
                    code="game_type_unsupported",
                    detail="Unsupported game type.",
                ),
            )
            return SupportedOptions(
                game_type=game_type if type(game_type) is int else 0,
                availability="unavailable",
                blockers=blockers,
                catalogs=(),
                presets=(),
            )
        blockers = tuple(b for b in self.blockers if b.game_type == game_type)
        catalogs = tuple(c for c in self.catalogs if c.game_type == game_type)
        gated = bool(self.release_blockers(game_type))
        presets = tuple(
            self._supported(p)
            for p in self.presets
            if p.active and not gated and self._catalog_for(p).game_type == game_type
        )
        return SupportedOptions(
            game_type=game_type,
            availability="supported" if presets else "unavailable",
            blockers=blockers,
            catalogs=catalogs,
            presets=presets,
            current_default=(
                self.current_default if game_type == DOTA_GAME_TYPE else None
            ),
        )

    def archive(
        self, game_type: int
    ) -> tuple[tuple[CatalogRecord, ...], tuple[DraftConfiguration, ...]]:
        catalogs = tuple(c for c in self.catalogs if c.game_type == game_type)
        snapshots = tuple(
            self._snapshot(p)
            for p in self.presets
            if self._catalog_for(p).game_type == game_type
        )
        return catalogs, snapshots

    def archive_games(self) -> tuple[ArchiveGame, ...]:
        games: list[ArchiveGame] = []
        for game_type in sorted({c.game_type for c in self.catalogs}):
            catalogs, configurations = self.archive(game_type)
            games.append(
                ArchiveGame(
                    game_type=game_type,
                    current_default=(
                        self.current_default if game_type == DOTA_GAME_TYPE else None
                    ),
                    catalogs=catalogs,
                    configurations=configurations,
                )
            )
        return tuple(games)


def _load(name: str) -> object:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


def _load_list(name: str) -> list[object]:
    value = _load(name)
    if type(value) is not list:
        raise ConfigurationError("invalid_registry", f"{name} must be a list.")
    return value


def load_archive() -> CatalogRegistry:
    executable = _load("orders.json")
    if type(executable) is not dict:
        raise ConfigurationError(
            "invalid_registry", "Executable archive must be an object."
        )
    try:
        return CatalogRegistry(
            catalogs=tuple(
                CatalogRecord.model_validate(_load(path.name))
                for path in sorted(DATA_DIR.glob("*-v*.json"))
            ),
            orders=tuple(OrderRecord.model_validate(o) for o in executable["orders"]),
            presets=tuple(
                PresetRecord.model_validate(p) for p in executable["presets"]
            ),
            provenance=tuple(
                ProvenanceRecord.model_validate(p) for p in executable["provenance"]
            ),
            current_default=PresetSelection.model_validate(
                executable["current_default"]
            ),
            blockers=tuple(
                Blocker.model_validate(b) for b in _load_list("blockers.json")
            ),
            candidates=tuple(
                CandidateRecord.model_validate(c) for c in _load_list("candidates.json")
            ),
        )
    except (KeyError, TypeError, ValidationError) as exc:
        raise ConfigurationError(
            "invalid_registry", "Bundled registry archive is invalid."
        ) from exc


@cache
def get_registry() -> CatalogRegistry:
    """Production archive only; fixture registries are passed explicitly."""
    return load_archive()
