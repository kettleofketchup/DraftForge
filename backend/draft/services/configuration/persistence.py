"""Model-boundary snapshot invariants and the narrow reset write path."""

import json
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from django.db import models, router, transaction

from common.cache_utils import invalidate_after_commit
from draft.catalogs.schemas import DraftConfiguration
from draft.catalogs.validation import validate_snapshot
from draft.services.configuration.errors import ConfigurationError
from draft.services.configuration.registry import RegistrySubject, registry_for_subject
from draft.services.configuration.resolution import configuration_for_new_game

if TYPE_CHECKING:
    from draft.models.hero import HeroDraft

PROTECTED_FIELDS = frozenset(
    {"draft_config", "configuration_revision", "game", "game_id"}
)


def _canonical_json(value: object) -> str:
    try:
        return json.dumps(value, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ConfigurationError(
            "invalid_configuration", "Draft configuration is not valid JSON."
        ) from exc


def _immutable() -> ConfigurationError:
    return ConfigurationError(
        "draft_configuration_immutable",
        "Draft configuration and revision can change only through a draft reset.",
    )


def validate_new_draft(draft: "HeroDraft", *, using: str) -> None:
    if (
        type(draft.configuration_revision) is not int
        or draft.configuration_revision != 1
    ):
        raise ConfigurationError(
            "invalid_configuration_revision", "A new draft must start at revision 1."
        )
    if (
        draft.pk is not None
        and type(draft).objects.using(using).nocache().filter(pk=draft.pk).exists()
    ):
        raise _immutable()
    game_model = draft._meta.get_field("game").related_model
    game = (
        game_model.objects.using(using)
        .nocache()
        .select_related("tournament")
        .get(pk=draft.game_id)
    )
    config = configuration_for_new_game(game, supplied=draft.draft_config)
    draft.draft_config = config.model_dump(mode="json")


def validate_existing_draft(
    draft: "HeroDraft", *, using: str, update_fields: Iterable[str] | None
) -> None:
    written = PROTECTED_FIELDS if update_fields is None else set(update_fields)
    if not PROTECTED_FIELDS.intersection(written):
        return
    stored = (
        type(draft)
        .objects.using(using)
        .nocache()
        .select_for_update()
        .only("draft_config", "configuration_revision", "game_id")
        .get(pk=draft.pk)
    )
    for field in ("draft_config", "configuration_revision", "game_id"):
        if field in written or (field == "game_id" and "game" in written):
            value = getattr(draft, field)
            previous = getattr(stored, field)
            if field == "draft_config":
                value, previous = _canonical_json(value), _canonical_json(previous)
            if value != previous or (
                field == "configuration_revision" and type(value) is not int
            ):
                raise _immutable()


class HeroDraftQuerySet(models.QuerySet["HeroDraft"]):
    def update(self, **kwargs: Any) -> int:
        if PROTECTED_FIELDS.intersection(kwargs):
            raise _immutable()
        return super().update(**kwargs)

    def bulk_update(
        self,
        objs: Iterable["HeroDraft"],
        fields: Iterable[str],
        batch_size: int | None = None,
    ) -> int:
        fields = tuple(fields)
        if PROTECTED_FIELDS.intersection(fields):
            raise _immutable()
        return super().bulk_update(objs, fields, batch_size=batch_size)

    def bulk_create(
        self,
        objs: Iterable["HeroDraft"],
        batch_size: int | None = None,
        ignore_conflicts: bool = False,
        update_conflicts: bool = False,
        update_fields: list[str] | None = None,
        unique_fields: list[str] | None = None,
    ) -> list["HeroDraft"]:
        if update_conflicts:
            raise _immutable()
        objs = list(objs)
        with transaction.atomic(using=self.db):
            for draft in objs:
                validate_new_draft(draft, using=self.db)
            result = super().bulk_create(
                objs,
                batch_size=batch_size,
                ignore_conflicts=ignore_conflicts,
                update_conflicts=update_conflicts,
                update_fields=update_fields,
                unique_fields=unique_fields,
            )
            for draft in result:
                if draft.pk is not None:
                    invalidate_after_commit(draft)
        return result


def persist_reset_configuration(draft: "HeroDraft", config: DraftConfiguration) -> None:
    if draft.pk is None or draft._state.adding:
        raise ConfigurationError("draft_not_persisted", "Reset requires a saved draft.")
    using = router.db_for_write(type(draft), instance=draft)
    with transaction.atomic(using=using):
        stored = (
            type(draft)
            .objects.using(using)
            .nocache()
            .select_for_update()
            .get(pk=draft.pk)
        )
        registry = registry_for_subject(RegistrySubject(kind="draft", pk=stored.pk))
        previous = validate_snapshot(stored.draft_config, registry=registry)
        proposed = validate_snapshot(config.model_dump(mode="json"), registry=registry)
        if (previous.game_type, previous.catalog_key) != (
            proposed.game_type,
            proposed.catalog_key,
        ):
            raise ConfigurationError(
                "catalog_change_requires_new_draft",
                "Changing catalog lineage requires a new draft.",
            )
        revision = stored.configuration_revision + 1
        payload = proposed.model_dump(mode="json")
        queryset = type(draft).objects.using(using).filter(pk=stored.pk)
        models.QuerySet.update(
            queryset, draft_config=payload, configuration_revision=revision
        )
        draft.draft_config = payload
        draft.configuration_revision = revision
        draft.game_id = stored.game_id
        invalidate_after_commit(draft)
