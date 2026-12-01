"""Owner selection resolution into frozen draft configuration snapshots."""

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
from draft.catalogs.validation import validate_selection, validate_snapshot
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
        config = _resolve_selection(
            game_type=game_type, selection=stored, registry=registry
        )
    except ConfigurationError as exc:
        state = "stale" if exc.code == "hero_draft_preset_stale" else "invalid"
        return ConfigurationStatus(state=state, code=exc.code)
    resolved = config.sequence_source.version
    return ConfigurationStatus(
        state="current" if resolved == stored.preset_version else "superseded",
        resolved_preset_version=resolved,
    )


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
