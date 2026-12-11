"""Public entry points other apps call; survey internals stay private to surveys."""

from datetime import datetime
from typing import Literal

from events.models import Event
from surveys.services.lifecycle import (
    close_event_surveys,
    pause_event,
    reconcile_completed_event,
    reconcile_enrolled_event,
)


def completed(event: Event, now: datetime) -> None:
    reconcile_completed_event(event=event, now=now)


def reopened(event_id: int, now: datetime) -> None:
    pause_event(event_id=event_id, now=now)


def closed(
    event_id: int, reason: Literal["cancelled", "deleted"], now: datetime
) -> None:
    close_event_surveys(event_id=event_id, reason=reason, now=now)


def attendance_finalized(event_id: int, now: datetime) -> None:
    reconcile_enrolled_event(event_id=event_id, now=now)
