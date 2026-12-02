from datetime import datetime

from django.db.models import F

from surveys.models import EventSurvey
from surveys.services.lifecycle import reconcile_enrolled_event


def reconcile_due_surveys(*, now: datetime, limit: int) -> int:
    if limit <= 0:
        return 0
    rows = list(
        EventSurvey.objects.filter(
            state__in=["waiting", "scheduled", "open", "paused"],
            event_id__isnull=False,
        )
        .order_by(F("last_reconciled_at").asc(nulls_first=True), "pk")
        .values_list("pk", "event_id")[:limit]
    )
    for event_id in dict.fromkeys(event_id for _, event_id in rows):
        reconcile_enrolled_event(event_id=event_id, now=now)
    return len(rows)
