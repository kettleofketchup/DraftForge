from typing import TYPE_CHECKING

from django.db import transaction

from app.models import CustomUser
from common.cache_utils import invalidate_model, invalidate_obj
from events.eligibility.store import refresh_members_eligibility
from league.models import League
from org.discord_names import PER_OBJECT_INVALIDATION_MAX
from org.models import Organization, OrgUser
from telemetry.logging import get_logger

if TYPE_CHECKING:
    from org.discord_sync.lifecycle import Transition

log = get_logger(__name__)


def after_membership_change(
    org_id: int, user_ids: list[int], transition: "Transition"
) -> None:
    ids = sorted(set(user_ids))
    if not ids or transition in {"unchanged", "protected"}:
        return

    def after_commit() -> None:
        members = list(
            OrgUser.objects.nocache()
            .filter(organization_id=org_id, user_id__in=ids)
            .order_by("pk")
        )
        querysets = [
            OrgUser.objects.nocache().filter(pk__in=[m.pk for m in members]),
            CustomUser.objects.nocache().filter(pk__in=ids),
            Organization.objects.nocache().filter(pk=org_id),
            League.objects.nocache().filter(organization_id=org_id),
        ]
        for queryset in querysets:
            try:
                if queryset.count() > PER_OBJECT_INVALIDATION_MAX:
                    invalidate_model(queryset.model)
                else:
                    for obj in queryset:
                        invalidate_obj(obj)
            except Exception:
                log.exception(
                    "membership_cache_invalidation_failed",
                    system="discord",
                    subsystem="members",
                    org_id=org_id,
                    model=queryset.model._meta.label_lower,
                )
        if transition != "tombstoned":
            try:
                refresh_members_eligibility(members)
            except Exception:
                log.exception(
                    "membership_eligibility_refresh_failed",
                    system="discord",
                    subsystem="members",
                    org_id=org_id,
                    count=len(members),
                )

    transaction.on_commit(after_commit)
