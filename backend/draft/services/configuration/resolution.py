"""Owner selection resolution into frozen draft configuration snapshots."""

from collections.abc import Mapping
from typing import TYPE_CHECKING

from draft.catalogs.registry import (
    DOTA_GAME_TYPE,
    SUPPORTED_GAME_TYPES,
    CatalogRegistry,
    get_registry,
)
from draft.catalogs.schemas import (
    ConfigurationStatus,
    DraftConfiguration,
    PresetSelection,
)
from draft.catalogs.validation import (
    canonical_digest,
    validate_selection,
    validate_snapshot,
)
from draft.services.configuration.errors import ConfigurationError
from draft.services.configuration.registry import RegistrySubject, registry_for_subject

if TYPE_CHECKING:
    from tournament.models import Game, Tournament


def _game_type(game_type: object) -> int:
    if type(game_type) is not int or game_type not in SUPPORTED_GAME_TYPES:
        raise ConfigurationError("game_type_unsupported", "Unsupported game type.")
    return game_type


def _resolve_selection(
    *, game_type: int, selection: PresetSelection, registry: CatalogRegistry
) -> DraftConfiguration:
    config = registry.resolve(selection)
    if config.game_type != game_type:
        raise ConfigurationError(
            "hero_draft_preset_game_mismatch",
            "This hero-draft preset belongs to a different game.",
        )
    return config


def resolve_configuration(
    *,
    game_type: int,
    selection: object | None,
    people_per_team: int | None,
    registry: CatalogRegistry | None = None,
) -> DraftConfiguration:
    registry = registry or get_registry()
    game_type = _game_type(game_type)
    if selection is None:
        if game_type != DOTA_GAME_TYPE:
            raise ConfigurationError(
                "deadlock_preset_required",
                "Choose a supported hero-draft preset for this game.",
            )
        return registry.default_dota()
    config = _resolve_selection(
        game_type=game_type, selection=validate_selection(selection), registry=registry
    )
    if people_per_team is not None and config.team_size != people_per_team:
        raise ConfigurationError(
            "hero_draft_team_size_mismatch",
            "Team size must match the hero-draft preset.",
        )
    return config


def configuration_status(
    *,
    game_type: int,
    selection: object | None,
    registry: CatalogRegistry | None = None,
    people_per_team: int | None = None,
) -> ConfigurationStatus:
    registry = registry or get_registry()
    try:
        game_type = _game_type(game_type)
        if selection is None:
            if game_type == DOTA_GAME_TYPE:
                return ConfigurationStatus(state="unconfigured")
            return ConfigurationStatus(
                state="unconfigured", code="deadlock_preset_required"
            )
        stored = validate_selection(selection)
        config = resolve_configuration(
            game_type=game_type,
            selection=selection,
            registry=registry,
            people_per_team=people_per_team,
        )
    except ConfigurationError as exc:
        state = "stale" if exc.code == "hero_draft_preset_stale" else "invalid"
        return ConfigurationStatus(state=state, code=exc.code)
    resolved = config.sequence_source.version
    return ConfigurationStatus(
        state="current" if resolved == stored.preset_version else "superseded",
        resolved_preset_version=resolved,
    )


OWNER_CONFIGURATION_FIELDS = (
    "auto_create_hero_drafts",
    "hero_draft_config",
    "game_type",
    "people_per_team",
)


def _plain_int(value: object) -> object:
    """Model choice defaults are IntEnum members; bools stay rejected."""
    if isinstance(value, int) and not isinstance(value, bool):
        return int(value)
    return value


def owner_configuration_values(owner: object) -> dict[str, object]:
    values = (
        owner
        if isinstance(owner, Mapping)
        else {field: getattr(owner, field) for field in OWNER_CONFIGURATION_FIELDS}
    )
    return {
        "auto_create_hero_drafts": values.get("auto_create_hero_drafts"),
        "hero_draft_config": values.get("hero_draft_config"),
        "game_type": _plain_int(values.get("game_type")),
        "people_per_team": _plain_int(values.get("people_per_team")),
    }


def _same_owner_values(left: dict[str, object], right: dict[str, object]) -> bool:
    return all(
        left[key] == right[key] and type(left[key]) is type(right[key])
        for key in ("auto_create_hero_drafts", "game_type", "people_per_team")
    ) and canonical_digest(left["hero_draft_config"]) == canonical_digest(
        right["hero_draft_config"]
    )


def validate_owner_configuration(
    *,
    before: Mapping[str, object] | None,
    effective: Mapping[str, object],
    registry: CatalogRegistry | None = None,
    require_active_selection: bool = False,
) -> None:
    effective = owner_configuration_values(effective)
    before = None if before is None else owner_configuration_values(before)
    if before is not None and _same_owner_values(before, effective):
        return
    selection = effective.get("hero_draft_config")
    if selection is None and not effective.get("auto_create_hero_drafts"):
        return
    game_type = _game_type(effective.get("game_type"))
    registry = registry or get_registry()
    if selection is None and game_type != DOTA_GAME_TYPE:
        raise ConfigurationError(
            "deadlock_preset_required",
            "Choose a Deadlock hero-draft preset before enabling auto-create.",
        )
    config = resolve_configuration(
        game_type=game_type,
        selection=selection,
        people_per_team=effective.get("people_per_team"),
        registry=registry,
    )
    if (
        require_active_selection
        and selection is not None
        and (
            before is None
            or canonical_digest(before.get("hero_draft_config"))
            != canonical_digest(selection)
        )
        and config.sequence_source.version
        != validate_selection(selection).preset_version
    ):
        raise ConfigurationError(
            "hero_draft_preset_superseded",
            "Choose the current version of this hero-draft preset.",
        )


def normalize_selection(selection: object | None) -> dict[str, object] | None:
    if selection is None:
        return None
    return validate_selection(selection).model_dump(mode="json")


def owner_configuration_status(
    *,
    game_type: object,
    selection: object | None,
    subject: RegistrySubject | None,
    people_per_team: int | None = None,
) -> ConfigurationStatus:
    game_type = _plain_int(game_type)
    if selection is None:
        return configuration_status(game_type=game_type, selection=None)
    try:
        registry = registry_for_subject(subject)
    except ConfigurationError as exc:
        state = "stale" if exc.code == "hero_draft_preset_stale" else "invalid"
        return ConfigurationStatus(state=state, code=exc.code)
    return configuration_status(
        game_type=game_type,
        selection=selection,
        registry=registry,
        people_per_team=people_per_team,
    )


def current_owner_selection(
    *, game_type: object, selection: object | None, subject: RegistrySubject | None
) -> object | None:
    """Upgrade a stored selection whose preset has a reviewed successor."""
    status = owner_configuration_status(
        game_type=game_type, selection=selection, subject=subject
    )
    if status.state != "superseded" or status.resolved_preset_version is None:
        return selection
    return {
        **validate_selection(selection).model_dump(mode="json"),
        "preset_version": status.resolved_preset_version,
    }


def _owner_selection(tournament: "Tournament") -> object | None:
    options = tournament._meta.get_field("draft_options").related_model
    return (
        options.objects.nocache()
        .filter(tournament_id=tournament.pk)
        .values_list("hero_draft_config", flat=True)
        .first()
    )


def configuration_for_new_game(
    game: "Game", supplied: object | None = None
) -> DraftConfiguration:
    if game.pk is not None:
        subject = RegistrySubject(kind="game", pk=game.pk)
    elif game.tournament_id is not None:
        subject = RegistrySubject(kind="tournament", pk=game.tournament_id)
    else:
        subject = None
    registry = registry_for_subject(subject)
    tournament = game.tournament
    if isinstance(supplied, DraftConfiguration):
        supplied = supplied.model_dump(mode="json")
    snapshot = (
        None if supplied is None else validate_snapshot(supplied, registry=registry)
    )
    if tournament is None:
        return snapshot or registry.default_dota()
    selection = _owner_selection(tournament)
    resolved = resolve_configuration(
        game_type=tournament.game_type,
        selection=selection,
        people_per_team=None if selection is None else tournament.people_per_team,
        registry=registry,
    )
    if snapshot is not None and snapshot != resolved:
        raise ConfigurationError(
            "configuration_owner_mismatch",
            "Draft configuration does not match its tournament configuration.",
        )
    return resolved


def tournament_configuration_values(tournament: "Tournament") -> dict[str, object]:
    values: dict[str, object] = {
        field: getattr(tournament, field)
        for field in ("auto_create_hero_drafts", "game_type", "people_per_team")
    }
    values["hero_draft_config"] = _owner_selection(tournament)
    return owner_configuration_values(values)
