"""Add and lift member RSVP restrictions. Signups are never changed here."""

from __future__ import annotations

import datetime

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser
from common.cache_utils import invalidate_after_commit
from org.models import OrgLog, OrgUser
from org.models_restrictions import MemberRsvpRestriction
from org.restrictions.queries import active_restriction
from telemetry.logging import get_logger

log = get_logger(__name__)


class RestrictionActive(Exception):
    """The member already has an active restriction."""


class RestrictionInactive(Exception):
    """The restriction is already lifted or expired."""


def _iso(value: datetime.datetime | None) -> str | None:
    return value.isoformat() if value else None


def _lock(org_user: OrgUser) -> OrgUser:
    return OrgUser.objects.nocache().select_for_update().get(pk=org_user.pk)


@transaction.atomic
def add_restriction(
    org_user: OrgUser,
    *,
    actor: CustomUser,
    reason: str,
    expires_at: datetime.datetime | None,
) -> MemberRsvpRestriction:
    locked = _lock(org_user)
    if active_restriction(locked, timezone.now()) is not None:
        raise RestrictionActive
    row = MemberRsvpRestriction.objects.create(
        org_user=locked, reason=reason, created_by=actor, expires_at=expires_at
    )
    OrgLog.objects.create(
        organization_id=locked.organization_id,
        actor=actor,
        action="add_rsvp_restriction",
        target_user_id=locked.user_id,
        details={"restriction_id": row.pk, "expires_at": _iso(expires_at)},
    )
    invalidate_after_commit(row, locked)
    log.info(
        "rsvp_restriction_added",
        system="org",
        subsystem="membership",
        org_id=locked.organization_id,
        user_id=locked.user_id,
        org_user_id=locked.pk,
        restriction_id=row.pk,
        actor_id=actor.pk,
        expires_at=_iso(expires_at),
    )
    return row


@transaction.atomic
def lift_restriction(
    restriction: MemberRsvpRestriction, *, actor: CustomUser
) -> MemberRsvpRestriction:
    locked_ou = _lock(restriction.org_user)
    row = MemberRsvpRestriction.objects.nocache().get(pk=restriction.pk)
    now = timezone.now()
    if not row.is_active(now):
        raise RestrictionInactive
    row.lifted_at = now
    row.lifted_by = actor
    row.save(update_fields=["lifted_at", "lifted_by"])
    OrgLog.objects.create(
        organization_id=locked_ou.organization_id,
        actor=actor,
        action="lift_rsvp_restriction",
        target_user_id=locked_ou.user_id,
        details={"restriction_id": row.pk},
    )
    invalidate_after_commit(row, locked_ou)
    log.info(
        "rsvp_restriction_lifted",
        system="org",
        subsystem="membership",
        org_id=locked_ou.organization_id,
        user_id=locked_ou.user_id,
        org_user_id=locked_ou.pk,
        restriction_id=row.pk,
        actor_id=actor.pk,
    )
    return row
