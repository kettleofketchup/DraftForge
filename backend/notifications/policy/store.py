"""Validated writes for cached policy and preference rows. Callers check permissions."""

from typing import TYPE_CHECKING, Any

from django.db import transaction

from common.cache_utils import invalidate_after_commit
from notifications.models import NotificationPreference, OrgNotificationPolicy
from telemetry.logging import get_logger

if TYPE_CHECKING:
    from app.models import CustomUser
    from org.models import Organization

log = get_logger(__name__)

POLICY_FIELDS: frozenset[str] = frozenset(
    {
        "opt_out_groups",
        "essential_keys",
        "group_overrides",
        "granularity",
        "dm_fallback_ephemeral",
    }
)


def _pk(obj: "Organization | int") -> int:
    return obj if isinstance(obj, int) else obj.pk


def update_policy(
    organization: "Organization | int",
    *,
    actor: "CustomUser | None",
    **fields: Any,
) -> OrgNotificationPolicy:
    unknown = set(fields) - POLICY_FIELDS
    if unknown:
        raise TypeError(f"unknown policy fields: {', '.join(sorted(unknown))}")
    org_id = _pk(organization)
    with transaction.atomic():
        policy = (
            OrgNotificationPolicy.objects.nocache()
            .filter(organization_id=org_id)
            .first()
        ) or OrgNotificationPolicy(organization_id=org_id)
        for name, value in fields.items():
            setattr(policy, name, value)
        policy.adopt_registry(
            groups="opt_out_groups" in fields, keys="essential_keys" in fields
        )
        policy.updated_by = actor
        policy.full_clean()
        policy.save()
        invalidate_after_commit(policy)
    log.info(
        "policy_updated",
        system="notifications",
        subsystem="policy",
        org_id=org_id,
        actor_id=actor.pk if actor else None,
        fields=sorted(fields),
    )
    return policy


def set_preference(
    user: "CustomUser",
    scope: str,
    *,
    opted_out: bool,
    organization: "Organization | int | None" = None,
) -> NotificationPreference:
    org_id = _pk(organization) if organization is not None else None
    with transaction.atomic():
        pref = (
            NotificationPreference.objects.nocache()
            .filter(user=user, organization_id=org_id, scope=scope)
            .first()
        ) or NotificationPreference(user=user, organization_id=org_id, scope=scope)
        pref.opted_out = opted_out
        pref.full_clean()
        pref.save()
        invalidate_after_commit(pref)
    return pref
