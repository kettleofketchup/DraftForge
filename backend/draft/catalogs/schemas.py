import re
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

Text = Annotated[
    str,
    StringConstraints(
        strict=True, strip_whitespace=True, min_length=1, max_length=2048
    ),
]
Key = Annotated[
    str,
    StringConstraints(
        strict=True, min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9-]*$"
    ),
]
Version = Annotated[
    str,
    StringConstraints(
        strict=True, max_length=64, pattern=r"^[1-9][0-9]*(?:\.[0-9]+)*$"
    ),
]
Digest = Annotated[str, StringConstraints(strict=True, pattern=r"^[0-9a-f]{64}$")]
HeroId = Annotated[int, Field(strict=True, ge=1, le=32767)]
GameType = Annotated[int, Field(strict=True, ge=1, le=2)]
TeamSize = Annotated[int, Field(strict=True, ge=1, le=64)]
HeroIds = Annotated[tuple[HeroId, ...], Field(min_length=1, max_length=1024)]


class ValueModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, json_schema_serialization_defaults_required=True
    )


class VersionedModel(ValueModel):
    schema_version: Literal[1] = 1

    @field_validator("schema_version", mode="before")
    @classmethod
    def strict_schema_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("schema_version must be an integer")
        return value


class PresetSelection(VersionedModel):
    preset_key: Key
    preset_version: Version


class PresetSequenceSource(ValueModel):
    kind: Literal["preset"] = "preset"
    key: Key
    version: Version


class SequenceStep(ValueModel):
    team: Literal["first", "second"]
    action: Literal["pick", "ban"]


Sequence = Annotated[tuple[SequenceStep, ...], Field(min_length=1, max_length=128)]
ProvenanceIds = Annotated[tuple[Key, ...], Field(min_length=1, max_length=64)]


class DraftConfiguration(VersionedModel):
    game_type: GameType
    catalog_key: Key
    catalog_version: Version
    catalog_digest: Digest
    pool_digest: Digest
    eligible_hero_ids: HeroIds
    sequence_source: Annotated[PresetSequenceSource, Field(discriminator="kind")]
    sequence_digest: Digest
    team_size: TeamSize
    sequence: Sequence
    provenance_ids: ProvenanceIds
    side_labels: Annotated[tuple[Text, ...], Field(min_length=2, max_length=2)]

    @model_validator(mode="after")
    def consistent_rules(self) -> Self:
        if len(set(self.eligible_hero_ids)) != len(self.eligible_hero_ids):
            raise ValueError("eligible hero IDs must be distinct")
        if len(self.sequence) > len(self.eligible_hero_ids):
            raise ValueError("each action requires a distinct eligible hero")
        if len(set(self.provenance_ids)) != len(self.provenance_ids):
            raise ValueError("provenance references must be distinct")
        for team in ("first", "second"):
            if (
                sum(
                    step.team == team and step.action == "pick"
                    for step in self.sequence
                )
                != self.team_size
            ):
                raise ValueError("pick count must match team size")
        return self


class HeroRecord(ValueModel):
    id: HeroId
    slug: Annotated[
        str,
        StringConstraints(
            strict=True, min_length=1, max_length=128, pattern=r"^[a-z0-9_][a-z0-9_-]*$"
        ),
    ]
    name: Text


class CatalogRecord(ValueModel):
    key: Key
    version: Version
    game_type: GameType
    digest: Digest
    build: Text
    source_url: Text
    retrieved_at: Text
    source_digest: Digest
    eligibility_policy: Text
    data_terms: Text
    asset_terms: Text
    catalog_verified: Annotated[bool, Field(strict=True)]
    eligibility_verified: Annotated[bool, Field(strict=True)]
    terms_verified: Annotated[bool, Field(strict=True)]
    heroes: Annotated[tuple[HeroRecord, ...], Field(min_length=1, max_length=1024)]

    @model_validator(mode="after")
    def unique_heroes(self) -> Self:
        if len({h.id for h in self.heroes}) != len(self.heroes):
            raise ValueError("duplicate catalog hero IDs")
        if len({h.slug for h in self.heroes}) != len(self.heroes):
            raise ValueError("duplicate catalog slugs")
        return self


class OrderRecord(ValueModel):
    key: Key
    version: Version
    game_type: GameType
    team_size: TeamSize
    sequence: Sequence
    sequence_digest: Digest

    @model_validator(mode="after")
    def pick_counts(self) -> Self:
        for team in ("first", "second"):
            if (
                sum(s.team == team and s.action == "pick" for s in self.sequence)
                != self.team_size
            ):
                raise ValueError("order pick count must match team size")
        return self


class ProvenanceRecord(ValueModel):
    id: Key
    order_key: Key
    order_version: Version
    competition: Text
    season: Text
    stage: Text
    rulebook_version: Text
    source_url: Text
    section: Text
    retrieved_at: Text
    source_digest: Digest | None
    limitations: Annotated[tuple[Text, ...], Field(min_length=1, max_length=32)]
    verified: Annotated[bool, Field(strict=True)]


class PresetRecord(ValueModel):
    key: Key
    version: Version
    catalog_key: Key
    catalog_version: Version
    order_key: Key
    order_version: Version
    eligible_hero_ids: HeroIds
    provenance_ids: ProvenanceIds
    side_labels: Annotated[tuple[Text, ...], Field(min_length=2, max_length=2)]
    active: Annotated[bool, Field(strict=True)] = True
    successor: PresetSelection | None = None


class CandidateRecord(ValueModel):
    order: OrderRecord
    provenance: Annotated[
        tuple[ProvenanceRecord, ...], Field(min_length=1, max_length=64)
    ]


class ResponseModel(BaseModel):
    model_config = ConfigDict(
        extra="ignore", frozen=True, json_schema_serialization_defaults_required=True
    )


class ConfigurationStatus(ResponseModel):
    state: Literal["unconfigured", "current", "superseded", "stale", "invalid"]
    resolved_preset_version: Version | None = None
    code: Text | None = None


class Blocker(ValueModel):
    game_type: Annotated[int, Field(strict=True)]
    code: Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z][a-z0-9_]*$")]
    detail: Text
    kind: Literal["release", "coverage"] = "release"


class SupportedPreset(ResponseModel):
    key: Key
    version: Version
    catalog_key: Key
    catalog_version: Version
    sequence_digest: Digest
    team_size: TeamSize
    action_count: Annotated[int, Field(strict=True, ge=1, le=128)]
    provenance: tuple[ProvenanceRecord, ...]
    side_labels: Annotated[tuple[Text, ...], Field(min_length=2, max_length=2)]
    eligible_count: Annotated[int, Field(strict=True, ge=1, le=1024)]
    eligibility_mode: Literal["current_pool"] = "current_pool"


class SupportedOptions(ResponseModel):
    schema_version: Literal[1] = 1
    game_type: Annotated[int, Field(strict=True)]
    availability: Literal["supported", "unavailable"]
    blockers: tuple[Blocker, ...]
    catalogs: tuple[CatalogRecord, ...]
    presets: tuple[SupportedPreset, ...]
    current_default: PresetSelection | None = None


class OptionsQuery(ValueModel):
    game_type: GameType

    @field_validator("game_type", mode="before")
    @classmethod
    def single_decimal(cls, value: object) -> object:
        if (
            type(value) is not list
            or len(value) != 1
            or type(value[0]) is not str
            or re.fullmatch(r"[1-9][0-9]{0,4}", value[0]) is None
        ):
            raise ValueError("game_type must be one supported integer")
        return int(value[0])


class ConfigurationReadError(ResponseModel):
    code: Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z][a-z0-9_]*$")]
    detail: Text


class ArchiveGame(ValueModel):
    game_type: GameType
    current_default: PresetSelection | None
    catalogs: Annotated[tuple[CatalogRecord, ...], Field(min_length=1)]
    configurations: tuple[DraftConfiguration, ...]

    @model_validator(mode="after")
    def same_game(self) -> Self:
        if any(c.game_type != self.game_type for c in self.catalogs) or any(
            c.game_type != self.game_type for c in self.configurations
        ):
            raise ValueError("archive records must belong to their game")
        return self


class ShippedArchive(VersionedModel):
    games: Annotated[tuple[ArchiveGame, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def sorted_unique_games(self) -> Self:
        types = [g.game_type for g in self.games]
        if types != sorted(set(types)):
            raise ValueError("games must be sorted by unique game_type")
        return self


class SubmitPickRequest(ValueModel):
    hero_id: HeroId
    client_picked_at: (
        Annotated[str, StringConstraints(strict=True, max_length=64)] | None
    ) = None


class HeroDraftConfigurationApi(ResponseModel):
    """Generated wire contract root; never instantiated."""

    draft_config: DraftConfiguration
    configuration_error: ConfigurationReadError | None
    selection: PresetSelection
    status: ConfigurationStatus
    options: SupportedOptions
