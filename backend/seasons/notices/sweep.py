from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Q

from seasons.models import SeasonNotice
from seasons.models.choices import NoticeStatus
from seasons.notices.reminders import create_due_reminders
from telemetry.logging import get_logger

log = get_logger(__name__)

REQUEUE_AFTER = timedelta(minutes=2)


def claim_due(now: datetime, limit: int = 200) -> list[int]:
    """Pending notices that need a task: never queued, or their task was lost."""
    with transaction.atomic():
        ids = list(
            SeasonNotice.objects.select_for_update()
            .filter(
                Q(lease_until__isnull=True) | Q(lease_until__lte=now),
                Q(enqueued_at__isnull=True) | Q(enqueued_at__lte=now - REQUEUE_AFTER),
                status=NoticeStatus.PENDING,
                next_attempt_at__lte=now,
            )
            .order_by("next_attempt_at", "pk")
            .values_list("pk", flat=True)[:limit]
        )
        SeasonNotice.objects.filter(pk__in=ids).update(enqueued_at=now)
    return ids


def run_sweep(now: datetime) -> list[int]:
    """Record due reminders, then return the notices that need a task."""
    try:
        create_due_reminders(now)
    except Exception:
        log.exception("season_reminders_failed", system="seasons", subsystem="notices")
    return claim_due(now)
