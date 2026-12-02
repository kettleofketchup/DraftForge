"""Public entry points other apps call; survey internals stay private to surveys."""

from datetime import datetime
from typing import Literal

from events.models import Event
from surveys.models import SurveyExport
from surveys.services.identity import (
    forget_invitation_identity,
    merge_invitation_identity,
)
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


def identity_merged(drop_user_id: int, keep_user_id: int) -> None:
    merge_invitation_identity(drop_user_id=drop_user_id, keep_user_id=keep_user_id)


def identity_forgotten(user_id: int) -> None:
    forget_invitation_identity(user_id=user_id)


def in_flight_exports(organization_id: int, now: datetime) -> int:
    """Leased survey exports counted against the organization's outbound limit."""
    return SurveyExport.objects.filter(
        destination_organization_id=organization_id,
        state="in_flight",
        lease_until__gt=now,
    ).count()
