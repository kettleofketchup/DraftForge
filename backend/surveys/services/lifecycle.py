from datetime import datetime, timedelta
from math import ceil
from typing import Literal
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, F

from app.models import CustomUser
from events.constants import EventState
from events.models import Event
from org.permissions import has_org_admin_access
from surveys.models import (
    EventSurvey,
    EventSurveySelection,
    EventSurveySelectionState,
    SurveyInvitation,
    SurveyRevision,
    SurveyTemplate,
)
from surveys.schemas import SurveyTiming
from surveys.services.audience import eligible_user_ids, prerequisites_ready
from surveys.types import SurveyConflict

TERMINAL = ("closed", "cancelled")


def _event_guard(event_id: int) -> EventSurveySelectionState:
    updated = EventSurveySelectionState.objects.filter(event_id=event_id).update(
        version=F("version") + 1
    )
    if not updated and not Event.objects.nocache().filter(pk=event_id).exists():
        raise SurveyConflict("event_missing")
    guard, _ = EventSurveySelectionState.objects.get_or_create(
        event_id=event_id, defaults={"version": 1}
    )
    return guard


def _admin(event: Event, actor: CustomUser) -> None:
    if not has_org_admin_access(actor, event.organization):
        raise PermissionDenied


def _fence(survey: EventSurvey) -> None:
    SurveyInvitation.objects.filter(survey=survey).update(
        invitation_fence=F("invitation_fence") + 1,
        invitation_lease_token=None,
        invitation_lease_until=None,
        reminder_fence=F("reminder_fence") + 1,
        reminder_lease_token=None,
        reminder_lease_until=None,
    )


def _save(survey: EventSurvey) -> None:
    previous = survey.state_version
    survey.state_version += 1
    values = {
        field.attname: getattr(survey, field.attname)
        for field in survey._meta.concrete_fields
        if not field.primary_key
    }
    if (
        EventSurvey.objects.filter(pk=survey.pk, state_version=previous).update(
            **values
        )
        != 1
    ):
        raise SurveyConflict("survey_changed")


def _enroll(event: Event, guard: EventSurveySelectionState) -> None:
    if event.state != EventState.COMPLETED or guard.delivery_started:
        return
    if guard.explicit_selection:
        templates = SurveyTemplate.objects.filter(
            eventsurveyselection__event=event,
            eventsurveyselection__selected=True,
            organization_id=event.organization_id,
            enabled=True,
            archived=False,
        )
    else:
        templates = SurveyTemplate.objects.filter(
            organization_id=event.organization_id,
            enabled=True,
            default_selected=True,
            archived=False,
        )
    for template in templates.select_related("current_revision"):
        if template.current_revision_id is None:
            continue
        survey, created = EventSurvey.objects.get_or_create(
            event=event,
            template=template,
            defaults={
                "organization_id": event.organization_id,
                "event_name": event.name,
                "template_title": template.current_revision.body["title"],
                "audience": template.audience,
                "timing": template.timing,
                "export_connection_id": template.export_connection_id,
                "export_destination": template.export_destination,
            },
        )
        if created:
            survey.current_revision = SurveyRevision.objects.create(
                survey=survey, body=template.current_revision.body
            )
            survey.save(update_fields=["current_revision"])


def _remaining(deadline: datetime, now: datetime) -> int:
    return max(0, ceil((deadline - now).total_seconds()))


def _pause(survey: EventSurvey, now: datetime) -> None:
    if survey.state not in {"scheduled", "open", "waiting"}:
        return
    if survey.cohort_frozen:
        anchor = (
            max(now, survey.delivery_due_at) if survey.state == "scheduled" else now
        )
        survey.delay_remaining_seconds = (
            _remaining(survey.delivery_due_at, now)
            if survey.state == "scheduled"
            else None
        )
        survey.window_remaining_seconds = _remaining(survey.closes_at, anchor)
        survey.reminder_remaining_seconds = (
            _remaining(survey.reminder_due_at, anchor)
            if survey.reminder_due_at is not None
            else None
        )
    survey.state = "paused"
    survey.delivery_due_at = survey.closes_at = survey.reminder_due_at = None
    _fence(survey)
    _save(survey)


def _terminal(survey: EventSurvey, state: str) -> None:
    if survey.state in TERMINAL:
        return
    survey.state = state
    _fence(survey)
    _save(survey)


def _publish(
    survey: EventSurvey, guard: EventSurveySelectionState, now: datetime
) -> None:
    if (
        not survey.selection_active
        or survey.state != "scheduled"
        or survey.delivery_due_at > now
    ):
        raise SurveyConflict("survey_not_deliverable")
    if survey.closes_at <= now:
        _terminal(survey, "closed")
        return
    guard.delivery_started = True
    guard.save(update_fields=["delivery_started"])
    survey.state = "open"
    _save(survey)


def _advance(
    event: Event, guard: EventSurveySelectionState, now: datetime
) -> tuple[UUID, ...]:
    changed: list[UUID] = []
    for survey in EventSurvey.objects.filter(event=event).exclude(state__in=TERMINAL):
        survey.last_reconciled_at = now
        _save(survey)
        ready = prerequisites_ready(event, audience=survey.audience)
        if not ready:
            if survey.state in {"scheduled", "open"}:
                _pause(survey, now)
            continue
        if not survey.cohort_frozen:
            if not survey.selection_active:
                continue
            timing = SurveyTiming.model_validate(survey.timing)
            survey.delivery_due_at = now + timedelta(seconds=timing.delay_seconds)
            survey.closes_at = survey.delivery_due_at + timedelta(
                seconds=timing.window_seconds
            )
            survey.reminder_due_at = (
                survey.delivery_due_at
                + timedelta(seconds=timing.reminder_after_seconds)
                if timing.reminder_after_seconds is not None
                else None
            )
            SurveyInvitation.objects.bulk_create(
                [
                    SurveyInvitation(survey=survey, user_id=user_id)
                    for user_id in eligible_user_ids(event, audience=survey.audience)
                ]
            )
            survey.cohort_frozen = True
            survey.state = "scheduled"
            _save(survey)
        elif survey.state == "paused":
            delay = survey.delay_remaining_seconds or 0
            survey.delivery_due_at = now + timedelta(seconds=delay)
            survey.closes_at = survey.delivery_due_at + timedelta(
                seconds=survey.window_remaining_seconds or 0
            )
            survey.reminder_due_at = (
                survey.delivery_due_at
                + timedelta(seconds=survey.reminder_remaining_seconds)
                if survey.reminder_remaining_seconds is not None
                else None
            )
            survey.state = "scheduled"
            _save(survey)
        eligible = eligible_user_ids(event, audience=survey.audience)
        removed = SurveyInvitation.objects.filter(
            survey=survey, suppressed=False
        ).exclude(user_id__in=eligible)
        removed.update(
            suppressed=True,
            invitation_fence=F("invitation_fence") + 1,
            reminder_fence=F("reminder_fence") + 1,
            invitation_lease_token=None,
            invitation_lease_until=None,
            reminder_lease_token=None,
            reminder_lease_until=None,
        )
        if survey.closes_at is not None and survey.closes_at <= now:
            _terminal(survey, "closed")
        elif (
            survey.state == "scheduled"
            and survey.selection_active
            and survey.delivery_due_at <= now
        ):
            _publish(survey, guard, now)
        changed.append(survey.pk)
    return tuple(changed)


@transaction.atomic
def reconcile_event(*, event_id: int, now: datetime) -> tuple[UUID, ...]:
    guard = _event_guard(event_id)
    event = Event.objects.nocache().get(pk=event_id)
    _enroll(event, guard)
    return _advance(event, guard, now)


def reconcile_completed_event(*, event: Event, now: datetime) -> tuple[UUID, ...]:
    """Called after the completion transaction has written the event state."""
    templates = SurveyTemplate.objects.filter(
        organization_id=event.organization_id,
        enabled=True,
        archived=False,
        current_revision__isnull=False,
    )
    explicit = EventSurveySelectionState.objects.filter(
        event_id=event.pk, explicit_selection=True
    )
    selected = templates.filter(
        eventsurveyselection__event_id=event.pk, eventsurveyselection__selected=True
    )
    defaults = templates.filter(default_selected=True)
    surveys = EventSurvey.objects.filter(event_id=event.pk).exclude(state__in=TERMINAL)
    if not (
        Event.objects.nocache()
        .filter(pk=event.pk)
        .filter(
            Exists(surveys)
            | (Exists(explicit) & Exists(selected))
            | (~Exists(explicit) & Exists(defaults))
        )
        .exists()
    ):
        return ()
    return reconcile_event(event_id=event.pk, now=now)


def reconcile_enrolled_event(*, event_id: int, now: datetime) -> tuple[UUID, ...]:
    if (
        not EventSurvey.objects.filter(event_id=event_id)
        .exclude(state__in=TERMINAL)
        .exists()
    ):
        return ()
    with transaction.atomic():
        guard = _event_guard(event_id)
        return _advance(Event.objects.nocache().get(pk=event_id), guard, now)


def pause_event(*, event_id: int, now: datetime) -> None:
    surveys = EventSurvey.objects.filter(event_id=event_id).exclude(state__in=TERMINAL)
    if not surveys.exists():
        return
    with transaction.atomic():
        _event_guard(event_id)
        for survey in surveys:
            _pause(survey, now)


def close_event_surveys(
    *, event_id: int, reason: Literal["cancelled", "deleted"], now: datetime
) -> None:
    if reason not in {"cancelled", "deleted"}:
        raise ValueError("invalid_close_reason")
    surveys = EventSurvey.objects.filter(event_id=event_id).exclude(state__in=TERMINAL)
    if not surveys.exists():
        return
    with transaction.atomic():
        _event_guard(event_id)
        for survey in surveys:
            _terminal(survey, "cancelled" if reason == "cancelled" else "closed")


@transaction.atomic
def set_event_selection(
    *, event_id: int, template_ids: frozenset[UUID], actor: CustomUser, now: datetime
) -> None:
    guard = _event_guard(event_id)
    event = Event.objects.nocache().select_related("organization").get(pk=event_id)
    _admin(event, actor)
    if guard.delivery_started:
        raise SurveyConflict("selection_locked")
    valid = set(
        SurveyTemplate.objects.filter(
            pk__in=template_ids,
            organization_id=event.organization_id,
            enabled=True,
            archived=False,
            current_revision__isnull=False,
        ).values_list("pk", flat=True)
    )
    if valid != template_ids:
        raise ValueError("invalid_survey_selection")
    _enroll(event, guard)
    for template_id in EventSurvey.objects.filter(event=event).values_list(
        "template_id", flat=True
    ):
        EventSurveySelection.objects.get_or_create(event=event, template_id=template_id)
    EventSurveySelection.objects.filter(event=event).update(selected=False)
    for template_id in template_ids:
        EventSurveySelection.objects.update_or_create(
            event=event, template_id=template_id, defaults={"selected": True}
        )
    guard.explicit_selection = True
    guard.save(update_fields=["explicit_selection"])
    _enroll(event, guard)
    for survey in EventSurvey.objects.filter(event=event):
        selected = survey.template_id in template_ids
        if survey.selection_active != selected:
            survey.selection_active = selected
            if not selected:
                _fence(survey)
            _save(survey)
    _advance(event, guard, now)


def start_delivery(*, survey_id: UUID, now: datetime) -> None:
    event_id = EventSurvey.objects.values_list("event_id", flat=True).get(pk=survey_id)
    if event_id is None:
        raise SurveyConflict("event_missing")
    with transaction.atomic():
        guard = _event_guard(event_id)
        event = Event.objects.nocache().get(pk=event_id)
        survey = EventSurvey.objects.get(pk=survey_id)
        if (
            not prerequisites_ready(event, audience=survey.audience)
            or not survey.future_invitations
            or survey.closes_at is None
            or survey.closes_at <= now
        ):
            raise SurveyConflict("survey_not_ready")
        if (
            survey.state == "open"
            and survey.selection_active
            and survey.closes_at > now
        ):
            guard.delivery_started = True
            guard.save(update_fields=["delivery_started"])
            return
        _publish(survey, guard, now)


def accepts_responses(survey: EventSurvey, *, now: datetime) -> bool:
    return bool(
        survey.selection_active
        and survey.state == "open"
        and survey.closes_at is not None
        and now < survey.closes_at
    )


@transaction.atomic
def close_survey(*, survey_id: UUID, actor: CustomUser, now: datetime) -> None:
    EventSurvey.objects.filter(pk=survey_id).update(
        state_version=F("state_version") + 1
    )
    survey = EventSurvey.objects.select_related("organization").get(pk=survey_id)
    if not has_org_admin_access(actor, survey.organization):
        raise PermissionDenied
    _terminal(survey, "closed")


@transaction.atomic
def set_future_invitations(
    *, survey_id: UUID, enabled: bool, actor: CustomUser, now: datetime
) -> None:
    EventSurvey.objects.filter(pk=survey_id).update(
        state_version=F("state_version") + 1
    )
    survey = EventSurvey.objects.select_related("organization").get(pk=survey_id)
    if not has_org_admin_access(actor, survey.organization):
        raise PermissionDenied
    if survey.state in TERMINAL:
        raise SurveyConflict("survey_closed")
    survey.future_invitations = enabled
    if not enabled:
        _fence(survey)
    _save(survey)
