from django.db import transaction
from django.db.models import QuerySet
from pydantic import ValidationError

from app.models import CustomUser
from common.cache_utils import invalidate_after_commit
from org.models import Organization, OrgLog, OrgTheme
from org.theme.schemas import (
    OrgThemeConfig,
    OrgThemeFields,
    OrgThemeUpdate,
    parse_stored_theme,
)
from telemetry.logging import get_logger

__all__ = ["clear_org_theme", "get_org_theme", "set_org_theme"]

log = get_logger(__name__)


def get_org_theme(org_id: int) -> OrgThemeConfig | None:
    row = OrgTheme.objects.filter(organization_id=org_id).first()
    if row is None:
        return None
    try:
        return parse_stored_theme(row.config)
    except ValidationError as exc:
        log.warning(
            "org_theme_invalid",
            system="org",
            subsystem="theme",
            org_id=org_id,
            fields=sorted(
                {str(error["loc"][0]) for error in exc.errors() if error["loc"]}
            ),
        )
        return None


def _locked_rows(org: Organization) -> QuerySet[OrgTheme]:
    """Lock the organization, then read past the cache.

    A cached row or cached missing row can be stale here, because invalidation runs
    after the previous writer released this lock.
    """
    Organization.objects.nocache().select_for_update().get(pk=org.pk)
    return OrgTheme.objects.nocache().filter(organization_id=org.pk)


def _changed_fields(stored: object, new: dict[str, str | None]) -> list[str]:
    old = stored if isinstance(stored, dict) else {}
    return [f for f in OrgThemeFields.model_fields if old.get(f) != new.get(f)]


def _record(
    org: Organization,
    actor: CustomUser | None,
    changed_fields: list[str],
    base: str | None,
) -> None:
    OrgLog.objects.create(
        organization=org,
        actor=actor,
        action="update",
        details={"area": "theme", "changed_fields": changed_fields},
    )
    org_id = org.pk
    actor_id = actor.pk if actor else None
    transaction.on_commit(
        lambda: log.info(
            "org_theme_updated",
            system="org",
            subsystem="theme",
            org_id=org_id,
            actor_id=actor_id,
            changed_fields=changed_fields,
            base=base,
        )
    )


def set_org_theme(
    org: Organization, *, actor: CustomUser | None, config: OrgThemeUpdate
) -> OrgThemeConfig:
    theme = OrgThemeConfig.model_validate(config.model_dump())
    stored = theme.model_dump(mode="json")
    with transaction.atomic():
        row = _locked_rows(org).first()
        changed_fields = _changed_fields(row.config if row else None, stored)
        if not changed_fields:
            return theme
        if row is None:
            row = OrgTheme(organization=org)
        row.config = stored
        row.save()
        invalidate_after_commit(row)
        _record(org, actor, changed_fields, theme.base)
    return theme


def clear_org_theme(org: Organization, *, actor: CustomUser | None) -> None:
    with transaction.atomic():
        rows = _locked_rows(org)
        row = rows.first()
        if row is None:
            return
        rows.delete()
        invalidate_after_commit(row)
        _record(org, actor, _changed_fields(row.config, {}), None)
