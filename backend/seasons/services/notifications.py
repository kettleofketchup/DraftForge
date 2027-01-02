from django.db import transaction
from django.db.models import Q

from app.models import CustomUser
from league.models import League
from notifications.models import NotificationPreference, group_scope
from notifications.policy import effective_catalog, set_preference
from notifications.registry import Channel, GroupKey
from org.models import Organization
from seasons import errors
from seasons.api_schemas import MyNotificationsOut, NotificationCatalogItem
from seasons.log_actions import SeasonLogAction
from seasons.models import Season
from seasons.notices.catalog import CATALOG
from seasons.notices.config import normalize_config, resolve_config
from seasons.notices.schemas import NotificationConfig
from seasons.selectors import TERMINAL_STATUSES
from seasons.services.audit import Actor, actor_id, log_season
from telemetry.logging import get_logger

log = get_logger(__name__)

UPDATES_SCOPE: str = group_scope(GroupKey.SEASON_UPDATES.value)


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


def discord_organization(league: League) -> Organization | None:
    organization = league.organization
    if organization is None or not organization.discord_server_id:
        return None
    return organization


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


def _updates_muted(user: CustomUser, organization: Organization) -> bool:
    opted_out: dict[int | None, bool] = dict(
        NotificationPreference.objects.nocache()
        .filter(
            Q(organization=organization) | Q(organization__isnull=True),
            user=user,
            scope=UPDATES_SCOPE,
        )
        .values_list("organization_id", "opted_out")
    )
    return opted_out.get(organization.pk, opted_out.get(None, False))


def my_notification_state(
    user: CustomUser, organization: Organization
) -> MyNotificationsOut:
    effective = effective_catalog(organization)
    types = [effective.type(spec.key) for spec in CATALOG]
    return MyNotificationsOut(
        updates_muted=_updates_muted(user, organization),
        can_mute=any(
            t.opt_outable and t.group == GroupKey.SEASON_UPDATES for t in types
        ),
        always_sent=[
            t.label for t in types if Channel.DM in t.channels and not t.opt_outable
        ],
    )


def set_updates_muted(
    user: CustomUser, organization: Organization, muted: bool
) -> None:
    set_preference(user, UPDATES_SCOPE, opted_out=muted, organization=organization)
    log.info(
        "season_updates_preference_set",
        system="seasons",
        subsystem="notifications",
        org_id=organization.pk,
        user_id=user.pk,
        muted=muted,
    )
