from typing import Any

import nh3
from django.db import transaction
from django.shortcuts import get_object_or_404

from league.models import League
from seasons import errors
from seasons.api_schemas import SaveAsTemplate, SeasonTemplateWrite
from seasons.models import LeagueSeasonSettings, Season, SeasonTemplate
from seasons.notices.config import normalize_config, resolve_config
from seasons.notices.schemas import NotificationConfig
from seasons.notices.targets import validate_targets
from seasons.services.audit import Actor, actor_id
from seasons.services.lifecycle import (
    config_values,
    fill_config_defaults,
    validate_config,
)
from telemetry.logging import get_logger

log = get_logger(__name__)

TEMPLATE_LIMIT = 50


def _lock_league(league: League) -> None:
    LeagueSeasonSettings.objects.select_for_update().get_or_create(league=league)


def _store(
    template: SeasonTemplate,
    data: SeasonTemplateWrite | SaveAsTemplate,
    config: dict[str, Any],
) -> None:
    """Needs the league lock."""
    league = template.league
    others = SeasonTemplate.objects.filter(league=league).exclude(pk=template.pk)
    if others.filter(name=data.name).exists():
        raise errors.season_error(
            errors.TEMPLATE_NAME_TAKEN,
            "This league already has a template with that name.",
        )
    template.name = data.name
    template.description = nh3.clean(data.description)
    template.is_default = data.is_default
    for field, value in config.items():
        setattr(template, field, value)
    fill_config_defaults(template, league)
    validate_config(template)
    if template.is_default:
        others.filter(is_default=True).update(is_default=False)
    template.save()


def _create(
    league: League,
    actor: Actor,
    data: SeasonTemplateWrite | SaveAsTemplate,
    config: dict[str, Any],
) -> SeasonTemplate:
    template = SeasonTemplate(league=league)
    with transaction.atomic():
        _lock_league(league)
        if SeasonTemplate.objects.filter(league=league).count() >= TEMPLATE_LIMIT:
            raise errors.season_error(
                errors.TEMPLATE_LIMIT,
                f"A league can keep at most {TEMPLATE_LIMIT} templates.",
            )
        _store(template, data, config)
    log.info(
        "season_template_created",
        system="seasons",
        subsystem="templates",
        template_id=template.pk,
        league_id=league.pk,
        actor_id=actor_id(actor),
    )
    return template


def _written_values(
    league: League, data: SeasonTemplateWrite, stored: NotificationConfig | None
) -> dict[str, Any]:
    """May ask Discord, so call it before taking the league lock."""
    values = config_values(data)
    if data.notifications is not None:
        config = normalize_config(data.notifications)
        validate_targets(league, config, stored)
        values["notifications"] = config.model_dump(mode="json")
    return values


def create_template(
    league: League, actor: Actor, data: SeasonTemplateWrite
) -> SeasonTemplate:
    return _create(league, actor, data, _written_values(league, data, None))


def save_as_template(
    season: Season, actor: Actor, data: SaveAsTemplate
) -> SeasonTemplate:
    notifications = resolve_config(season.notifications).model_copy(
        update={"enabled": data.notifications_enabled}
    )
    return _create(
        season.league,
        actor,
        data,
        config_values(season)
        | {"notifications": notifications.model_dump(mode="json")},
    )


def update_template(
    template: SeasonTemplate, actor: Actor, data: SeasonTemplateWrite
) -> SeasonTemplate:
    config = _written_values(
        template.league, data, resolve_config(template.notifications)
    )
    with transaction.atomic():
        _lock_league(template.league)
        locked = get_object_or_404(
            SeasonTemplate.objects.select_related("league"), pk=template.pk
        )
        _store(locked, data, config)
    log.info(
        "season_template_updated",
        system="seasons",
        subsystem="templates",
        template_id=locked.pk,
        league_id=locked.league_id,
        actor_id=actor_id(actor),
    )
    return locked


def delete_template(template: SeasonTemplate, actor: Actor) -> None:
    template_id, league_id = template.pk, template.league_id
    with transaction.atomic():
        _lock_league(template.league)
        template.delete()
    log.info(
        "season_template_deleted",
        system="seasons",
        subsystem="templates",
        template_id=template_id,
        league_id=league_id,
        actor_id=actor_id(actor),
    )
