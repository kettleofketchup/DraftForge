from datetime import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from app.models import CustomUser
from org.models import Organization, OrgLog
from orgsites.labels import (
    HOLD,
    MAX_NAMES,
    LabelError,
    check_reserved,
    normalize_label,
)
from orgsites.models import OrgSiteLabel
from telemetry.logging import get_logger

log = get_logger(__name__)


def active_label(organization_id: int) -> str | None:
    return (
        OrgSiteLabel.objects.filter(
            organization_id=organization_id, released_at__isnull=True
        )
        .values_list("label", flat=True)
        .first()
    )


def held_labels(organization_id: int) -> list[tuple[str, datetime]]:
    rows = (
        OrgSiteLabel.objects.filter(
            organization_id=organization_id, released_at__gt=timezone.now() - HOLD
        )
        .order_by("released_at", "pk")
        .values_list("label", "released_at")
    )
    return [(label, released_at + HOLD) for label, released_at in rows]


def _lock_org(org: Organization) -> None:
    Organization.objects.nocache().select_for_update().get(pk=org.pk)


def _claimable(row: OrgSiteLabel, org: Organization) -> bool:
    if row.organization_id == org.pk:
        return True
    if row.released_at is None or row.released_at + HOLD > timezone.now():
        return False
    return Organization.objects.nocache().filter(pk=row.organization_id).exists()


def set_label(org: Organization, raw: str, *, actor: CustomUser | None) -> str:
    label = normalize_label(raw)
    with transaction.atomic():
        _lock_org(org)
        old = active_label(org.pk)
        if old == label:
            return label
        check_reserved(label)

        row = OrgSiteLabel.objects.select_for_update().filter(label=label).first()
        if row is not None and not _claimable(row, org):
            raise LabelError("label_taken")

        names = {name for name, _ in held_labels(org.pk)} | {label}
        if old is not None:
            names.add(old)
        if len(names) > MAX_NAMES:
            raise LabelError("too_many_held")

        OrgSiteLabel.objects.filter(
            organization_id=org.pk, released_at__isnull=True
        ).update(released_at=timezone.now())
        row = row or OrgSiteLabel(label=label)
        row.organization = org
        row.released_at = None
        try:
            with transaction.atomic():
                row.save()
        except IntegrityError as exc:
            raise LabelError("label_taken") from exc

        OrgLog.objects.create(
            organization=org,
            actor=actor,
            action="set_subdomain",
            details={"old": old, "new": label},
        )
        transaction.on_commit(
            lambda: log.info(
                "org_site_label_set",
                system="org",
                subsystem="orgsites",
                org_id=org.pk,
                old=old,
                new=label,
                actor_id=actor.pk if actor else None,
            )
        )
    return label


def release_label(org: Organization, *, actor: CustomUser | None) -> bool:
    with transaction.atomic():
        _lock_org(org)
        old = active_label(org.pk)
        if old is None:
            return False
        OrgSiteLabel.objects.filter(
            organization_id=org.pk, released_at__isnull=True
        ).update(released_at=timezone.now())
        OrgLog.objects.create(
            organization=org,
            actor=actor,
            action="release_subdomain",
            details={"old": old},
        )
        transaction.on_commit(
            lambda: log.info(
                "org_site_label_released",
                system="org",
                subsystem="orgsites",
                org_id=org.pk,
                old=old,
                actor_id=actor.pk if actor else None,
            )
        )
    return True


def delete_label_row(row: OrgSiteLabel, *, actor: CustomUser | None) -> None:
    """Free a name at once, without a hold. Only for site admins."""
    label, org_id = row.label, row.organization_id
    with transaction.atomic():
        row.delete()
        if (
            org_id is not None
            and Organization.objects.nocache().filter(pk=org_id).exists()
        ):
            OrgLog.objects.create(
                organization_id=org_id,
                actor=actor,
                action="release_subdomain",
                details={"old": label, "by": "site_admin"},
            )
        transaction.on_commit(
            lambda: log.info(
                "org_site_label_deleted",
                system="org",
                subsystem="orgsites",
                org_id=org_id,
                old=label,
                actor_id=actor.pk if actor else None,
            )
        )
