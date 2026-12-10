from functools import cache

from .registry import CatalogRegistry, get_registry
from .schemas import (
    CatalogRecord,
    HeroRecord,
    OrderRecord,
    PresetRecord,
    PresetSelection,
    ProvenanceRecord,
    SequenceStep,
)
from .validation import ConfigurationError, canonical_digest

FIXTURE_PROFILES = frozenset({"synthetic-v1", "synthetic-v2", "synthetic-withdrawn"})
_TEAMS = {"F": "first", "S": "second"}
_ACTIONS = {"b": "ban", "p": "pick"}


def _steps(compact: str) -> tuple[SequenceStep, ...]:
    return tuple(
        SequenceStep(team=_TEAMS[token[0]], action=_ACTIONS[token[1]])
        for token in compact.split()
    )


SYNTHETIC_SEQUENCES: dict[str, tuple[SequenceStep, ...]] = {
    "synthetic-deadlock-16": _steps("Fb Sb Fp Sp Sp Fp Fp Sp Sb Fb Sp Fp Fp Sp Sp Fp"),
    "synthetic-deadlock-18": _steps(
        "Fb Sb Fb Sb Fp Sp Sp Fp Sp Fp Sb Fb Sp Fp Fp Sp Fp Sp"
    ),
}


def _catalog(version: str, heroes: tuple[HeroRecord, ...]) -> CatalogRecord:
    return CatalogRecord(
        key="synthetic-deadlock",
        version=version,
        game_type=2,
        digest=canonical_digest([hero.model_dump(mode="json") for hero in heroes]),
        build=f"Synthetic fixture version {version}; not game data",
        source_url="fixture:compiled-synthetic-records",
        retrieved_at="2026-12-01",
        source_digest=canonical_digest(
            [hero.model_dump(mode="json") for hero in heroes]
        ),
        eligibility_policy="Synthetic IDs for isolated tests only; not a real eligible pool.",
        data_terms="Synthetic test records; no upstream game data.",
        asset_terms="No artwork or image URLs.",
        catalog_verified=True,
        eligibility_verified=True,
        terms_verified=True,
        heroes=heroes,
    )


@cache
def synthetic_registry(profile: str = "synthetic-v1") -> CatalogRegistry:
    """Explicit injection only; no ambient settings or request-context override."""
    if profile not in FIXTURE_PROFILES:
        raise ConfigurationError(
            "fixture_profile_unknown", "Unknown compiled fixture profile."
        )
    production = get_registry()
    heroes = tuple(
        HeroRecord(id=i, slug=f"synthetic-hero-{i}", name=f"Synthetic hero {i}")
        for i in range(1, 34)
    )
    catalogs = production.catalogs + (_catalog("1", heroes[:32]),)
    orders = production.orders
    provenance = production.provenance
    presets = production.presets
    current = production.current_default
    dota_version = current.preset_version
    bumped = profile == "synthetic-v2"
    if bumped:
        base = next(
            p
            for p in presets
            if (p.key, p.version) == (current.preset_key, current.preset_version)
        )
        dota = next(
            c
            for c in production.catalogs
            if (c.key, c.version) == (base.catalog_key, base.catalog_version)
        )
        dota_version = str(int(base.version) + 1)
        dota_heroes = dota.heroes + (
            HeroRecord(
                id=32767, slug="synthetic-dota-added", name="Synthetic Dota addition"
            ),
        )
        dota_bump = dota.model_copy(
            update={
                "version": dota_version,
                "heroes": dota_heroes,
                "digest": canonical_digest(
                    [hero.model_dump(mode="json") for hero in dota_heroes]
                ),
                "build": f"Synthetic Dota version {dota_version}; not a shipped roster",
            }
        )
        catalogs += (dota_bump, _catalog("2", heroes[:31] + heroes[32:]))
        previous_dota = base.model_copy(
            update={
                "active": False,
                "successor": PresetSelection(
                    preset_key=base.key, preset_version=dota_version
                ),
            }
        )
        next_dota = base.model_copy(
            update={
                "version": dota_version,
                "catalog_version": dota_version,
                "eligible_hero_ids": tuple(hero.id for hero in dota_heroes),
            }
        )
        presets = tuple(p for p in presets if p is not base) + (
            previous_dota,
            next_dota,
        )
    for key, sequence in SYNTHETIC_SEQUENCES.items():
        order = OrderRecord(
            key=f"{key}-order",
            version="1",
            game_type=2,
            team_size=6,
            sequence=sequence,
            sequence_digest=canonical_digest(
                [step.model_dump(mode="json") for step in sequence]
            ),
        )
        source = ProvenanceRecord(
            id=f"{key}-fixture-source",
            order_key=order.key,
            order_version="1",
            competition="Synthetic fixture; not a tournament",
            season="Synthetic",
            stage="Synthetic",
            rulebook_version="Synthetic 1",
            source_url="fixture:compiled-synthetic-order",
            section="Synthetic ordinary order",
            retrieved_at="2026-12-01",
            source_digest=order.sequence_digest,
            limitations=(
                "Synthetic test data only; no eligibility or organizer affiliation claimed.",
            ),
            verified=True,
        )
        preset = PresetRecord(
            key=key,
            version="1",
            catalog_key="synthetic-deadlock",
            catalog_version="1",
            order_key=order.key,
            order_version="1",
            eligible_hero_ids=tuple(range(1, 33)),
            provenance_ids=(source.id,),
            side_labels=("First slot", "Second slot"),
            active=profile == "synthetic-v1",
            successor=PresetSelection(preset_key=key, preset_version="2")
            if bumped
            else None,
        )
        orders += (order,)
        provenance += (source,)
        presets += (preset,)
        if bumped:
            presets += (
                preset.model_copy(
                    update={
                        "version": "2",
                        "catalog_version": "2",
                        "eligible_hero_ids": tuple(range(1, 32)) + (33,),
                        "active": True,
                        "successor": None,
                    }
                ),
            )
    return CatalogRegistry(
        catalogs=catalogs,
        orders=orders,
        presets=presets,
        provenance=provenance,
        current_default=PresetSelection(
            preset_key=current.preset_key, preset_version=dota_version
        ),
    )
