"""Settle an event's imported receipts before the event is deleted.

Runs from the event ``pre_delete`` receiver, inside the deletion
transaction. ``prepare_event_deletion`` first locks every organization and
then every event the delete reaches, each in ascending order, so imports
and multi-event deletes serialize. Any failure rolls the deletion back with
it. Deleting an event removes provenance and the mapped
invitation guard, never the source contact:

- ``organization`` mode: holders keep their status and live credit. A
  former duplicate settles once as an independent contact (echo evidence is
  rechecked); quarantined duplicates stay suppressed.
- ``event`` mode: unretracted receipts become non-holding ``not_applicable``;
  historical credits survive with no event.

Retracted receipts stay retracted, and no local point is restored: the
event's sends go with it. Each receipt gets an ``update_external_contact``
audit freezing its prior event, guard and accounting state.
"""

from __future__ import annotations

from typing import Any

from django.db import transaction
from django.db.models import Model, QuerySet

from events.models import Event
from org.integration import points
from org.integration.event_lock import lock_event
from org.models import Organization, OrgLog
from org.models_promotion_policy import CreditMode
from org.models_promotion_sync import (
    AssociationState,
    ExternalPromotionReceipt,
    PointReason,
    PointStatus,
)
from telemetry.logging import get_logger

log = get_logger(__name__)

__all__ = ["prepare_event_deletion", "release_event_promotion_points"]


def lock_organization(org_id: int) -> None:
    """The import's organization lock (NO KEY UPDATE)."""
    list(
        Organization.objects.nocache()
        .select_for_update(no_key=True)
        .filter(pk=org_id)
        .values_list("pk", flat=True)
    )


def prepare_event_deletion(event: Event, origin: Model | QuerySet[Any] | None) -> bool:
    """Lock all collector roots canonically before the first transition."""
    model = origin.model if isinstance(origin, QuerySet) else type(origin)
    if model is Event:
        events = (
            origin
            if isinstance(origin, QuerySet)
            else Event.objects.nocache().filter(pk=event.pk)
        )
    elif model is Organization:
        org_ids = (
            origin.values_list("pk", flat=True)
            if isinstance(origin, QuerySet)
            else [origin.pk]
        )
        events = Event.objects.nocache().filter(organization_id__in=org_ids)
    else:
        events = Event.objects.nocache().filter(pk=event.pk)
    scope = list(events.values_list("pk", "organization_id"))
    for org_id in sorted({org_id for _, org_id in scope}):
        lock_organization(org_id)
    for event_id in sorted({event_id for event_id, _ in scope}):
        lock_event(event_id)
    return model is Organization


def _detach(receipt: ExternalPromotionReceipt) -> None:
    fields = ["event"]
    receipt.event = None
    if (
        receipt.credit_mode == CreditMode.EVENT
        and receipt.point_status != PointStatus.RETRACTED
    ):
        # A legacy holder may not hold without an event.
        receipt.holds_point = False
        receipt.point_status = PointStatus.NOT_APPLICABLE
        receipt.point_reason = PointReason.NONE
        fields += ["holds_point", "point_status", "point_reason"]
    with ExternalPromotionReceipt.source_update():
        receipt.save(update_fields=fields)


def _release_duplicate(receipt: ExternalPromotionReceipt) -> None:
    if receipt.association_state == AssociationState.QUARANTINED:
        return
    receipt.point_status = PointStatus.NOT_APPLICABLE
    receipt.save(update_fields=["point_status"])
    points.settle(receipt)


@transaction.atomic
def release_event_promotion_points(event: Event) -> None:
    lock_organization(event.organization_id)
    lock_event(event.pk)
    receipts = list(
        ExternalPromotionReceipt.objects.select_for_update()
        .filter(event_id=event.pk)
        .order_by("source_contact_id")
    )
    if not receipts:
        return
    guard_holders = {
        r.discord_id: r.source_contact_id
        for r in receipts
        if r.holds_point and points.invitation_key(r) is not None
    }
    released = 0
    for receipt in receipts:
        previous = points.snapshot(receipt)
        guard = points.invitation_key(receipt)
        _detach(receipt)
        if (
            receipt.credit_mode == CreditMode.ORGANIZATION
            and previous["point_status"] == PointStatus.DUPLICATE
        ):
            _release_duplicate(receipt)
            released += 1
        details: dict[str, Any] = {
            "trigger": "event_deleted",
            "source_contact_id": receipt.source_contact_id,
            "old_event_id": event.pk,
            "guard_event_id": None if guard is None else guard[1],
            "guard_holder_source_id": (
                None if guard is None else guard_holders.get(receipt.discord_id)
            ),
            "previous_status": previous["point_status"],
            "previous": previous,
            "point": receipt.point_status,
            "live_credit_ids": points.snapshot(receipt)["live_credit_ids"],
        }
        OrgLog.objects.create(
            organization_id=receipt.organization_id,
            actor=None,
            action="update_external_contact",
            details=details,
        )
    log.info(
        "promo_event_receipts_detached",
        system="org",
        subsystem="integration",
        org_id=event.organization_id,
        event_id=event.pk,
        receipts=len(receipts),
        duplicates_released=released,
    )
