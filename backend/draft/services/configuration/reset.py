"""Locked reset modes: owner adoption for staff, snapshot retention for slots."""

from functools import partial
from typing import TYPE_CHECKING

from django.db import models, transaction

from common.cache_utils import invalidate_after_commit
from draft.catalogs.schemas import DraftConfiguration
from draft.catalogs.validation import ConfigurationError, validate_snapshot
from draft.models import DraftTeam, HeroDraft, HeroDraftRound, HeroDraftState
from draft.services.configuration.persistence import persist_reset_configuration
from draft.services.configuration.registry import RegistrySubject, registry_for_subject
from draft.services.configuration.resolution import (
    resolve_configuration,
    tournament_configuration_values,
)
from draft.services.hero_chat import (
    reconcile_draft_memberships,
    repoint_draft_memberships,
)
from telemetry.logging import get_logger

if TYPE_CHECKING:
    from tournament.models import Game

log = get_logger(__name__)


def _reset(
    draft: HeroDraft, game: "Game", config: DraftConfiguration | None
) -> HeroDraft:
    teams = list(
        DraftTeam.objects.nocache()
        .select_for_update()
        .filter(draft=draft)
        .order_by("pk")
    )
    reserve = draft.snapshot_timer_options(game.tournament)
    if config is not None:
        persist_reset_configuration(draft, config)
    else:
        draft.configuration_revision += 1
        models.QuerySet.update(
            HeroDraft.objects.filter(pk=draft.pk),
            configuration_revision=draft.configuration_revision,
        )
    for team in teams:
        team.is_ready = False
        team.is_connected = False
        team.is_first_pick = None
        team.is_radiant = None
        team.reserve_time_remaining = reserve
        team.save()
    HeroDraftRound.objects.filter(draft=draft).delete()
    draft.state = HeroDraftState.WAITING_FOR_CAPTAINS
    draft.roll_winner = None
    draft.paused_at = None
    draft.resuming_until = None
    draft.is_manual_pause = False
    draft.save(
        update_fields=[
            "state",
            "roll_winner",
            "paused_at",
            "resuming_until",
            "is_manual_pause",
            "timer_enabled",
            "grace_time_ms",
            "updated_at",
        ]
    )
    reconcile_draft_memberships(draft.pk)
    invalidate_after_commit(draft, game, *teams)
    return draft


def reset_for_staff(draft_id: int) -> HeroDraft:
    game_model = HeroDraft._meta.get_field("game").related_model
    game_id = (
        HeroDraft.objects.nocache().values_list("game_id", flat=True).get(pk=draft_id)
    )
    with transaction.atomic():
        game = (
            game_model.objects.nocache()
            .select_for_update(of=("self",))
            .select_related("tournament")
            .get(pk=game_id)
        )
        draft = (
            HeroDraft.objects.nocache()
            .select_for_update()
            .get(pk=draft_id, game_id=game.pk)
        )
        registry = registry_for_subject(RegistrySubject(kind="draft", pk=draft.pk))
        if game.tournament is None:
            config = registry.default_dota()
        else:
            values = tournament_configuration_values(game.tournament)
            config = resolve_configuration(
                game_type=values["game_type"],
                selection=values["hero_draft_config"],
                people_per_team=None
                if values["hero_draft_config"] is None
                else values["people_per_team"],
                registry=registry,
            )
        # Validate lineage before any destructive write.
        previous = validate_snapshot(draft.draft_config, registry=registry)
        if (previous.game_type, previous.catalog_key) != (
            config.game_type,
            config.catalog_key,
        ):
            raise ConfigurationError(
                "catalog_change_requires_new_draft",
                "Changing catalog lineage requires a new draft.",
            )
        return _reset(draft, game, config)


def reset_for_lineup_correction(draft: HeroDraft, game: "Game") -> HeroDraft:
    """Caller holds the draft lock; the catalog snapshot is kept."""
    return _reset(draft, game, None)


def reset_for_slot_change(game: "Game") -> HeroDraft | None:
    """Caller holds the Game transaction and lock; pre_save sees the old slots."""
    using = game._state.db or "default"
    prior = type(game).objects.using(using).nocache().get(pk=game.pk)
    new_ids = {
        "radiant_team_id": game.radiant_team_id,
        "dire_team_id": game.dire_team_id,
    }
    old_ids = {
        "radiant_team_id": prior.radiant_team_id,
        "dire_team_id": prior.dire_team_id,
    }
    draft = (
        HeroDraft.objects.using(using)
        .nocache()
        .select_for_update()
        .filter(game_id=game.pk)
        .first()
    )
    if draft is None:
        return None
    context = {
        "draft_id": draft.pk,
        "game_id": game.pk,
        "prior_radiant_team_id": old_ids["radiant_team_id"],
        "new_radiant_team_id": new_ids["radiant_team_id"],
        "prior_dire_team_id": old_ids["dire_team_id"],
        "new_dire_team_id": new_ids["dire_team_id"],
    }
    if None in new_ids.values():
        transaction.on_commit(
            partial(
                log.info,
                "herodraft_deleted_on_team_cleared",
                system="herodraft",
                subsystem="configuration",
                **context,
            ),
            using=using,
            robust=True,
        )
        draft.delete()
        return None
    try:
        validate_snapshot(
            draft.draft_config,
            registry=registry_for_subject(RegistrySubject(kind="draft", pk=draft.pk)),
        )
    except ConfigurationError as exc:
        transaction.on_commit(
            partial(
                log.error,
                "herodraft_invalidated_corrupt_snapshot",
                system="herodraft",
                subsystem="configuration",
                code=exc.code,
                **context,
            ),
            using=using,
            robust=True,
        )
        draft.delete()
        return None
    transaction.on_commit(
        partial(
            log.info,
            "herodraft_reset_on_team_change",
            system="herodraft",
            subsystem="configuration",
            **context,
        ),
        using=using,
        robust=True,
    )
    replacements = {
        old_ids["radiant_team_id"]: new_ids["radiant_team_id"],
        old_ids["dire_team_id"]: new_ids["dire_team_id"],
    }
    teams = (
        DraftTeam.objects.using(using)
        .nocache()
        .select_for_update()
        .filter(draft=draft)
        .order_by("pk")
    )
    for team in teams:
        if team.tournament_team_id in replacements:
            team.tournament_team_id = replacements[team.tournament_team_id]
            team.save(update_fields=["tournament_team"])
    repoint_draft_memberships(draft.pk, old_ids.values(), new_ids.values())
    return _reset(draft, game, None)
