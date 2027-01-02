from django.db import transaction

from notifications.policy import effective_catalog
from org.models import Organization
from seasons import errors
from seasons.api_schemas import NotificationCatalogItem
from seasons.log_actions import SeasonLogAction
from seasons.models import Season
from seasons.notices.catalog import CATALOG
from seasons.notices.config import normalize_config, resolve_config
from seasons.notices.schemas import NotificationConfig
from seasons.selectors import TERMINAL_STATUSES
from seasons.services.audit import Actor, actor_id, log_season
from telemetry.logging import get_logger

log = get_logger(__name__)


def notification_catalog(
    organization: Organization | None,
) -> list[NotificationCatalogItem]:
    effective = {t.key: t for t in effective_catalog(organization).types}
    return [
        NotificationCatalogItem(
            key=spec.key,
            label=effective[spec.key].label,
            description=effective[spec.key].description,
            group=effective[spec.key].group,
            mutable=effective[spec.key].opt_outable,
            options=list(spec.options),
            placeholders=list(spec.placeholders),
        )
        for spec in CATALOG
    ]


def update_notifications(
    season: Season, actor: Actor, data: NotificationConfig
) -> Season:
    stored = normalize_config(data).model_dump(mode="json")
    with transaction.atomic():
        locked = Season.objects.select_for_update().get(pk=season.pk)
        if locked.status in TERMINAL_STATUSES:
            raise errors.season_error(
                errors.SEASON_FROZEN, "This season has already finished."
            )
        before = resolve_config(locked.notifications)
        after = resolve_config(stored)
        locked.notifications = stored
        locked.save(update_fields=["notifications", "updated_at"])
        if before == after:
            return locked
        messages = [
            new.key
            for old, new in zip(before.messages, after.messages, strict=True)
            if old != new
        ]
        log_season(
            locked,
            actor,
            SeasonLogAction.SEASON_UPDATED,
            details={"fields": ["notifications"], "messages": messages},
        )
    log.info(
        "season_notifications_updated",
        system="seasons",
        subsystem="notifications",
        season_id=locked.pk,
        enabled=after.enabled,
        messages=messages,
        actor_id=actor_id(actor),
    )
    return locked
