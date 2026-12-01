from collections.abc import Callable
from datetime import datetime
from typing import TypeVar
from uuid import UUID

from django.db import OperationalError, connection, transaction
from django.db.models import F
from django.http import Http404

from app.models import CustomUser
from events.models import Event
from surveys.api_schemas import DraftResult, SubmissionResult
from surveys.delivery.queue import queue_response_export
from surveys.models import EventSurvey, SurveyDraft, SurveyInvitation, SurveyResponse
from surveys.schemas import AnswerMap, QuestionnaireBody, validate_answers
from surveys.services.audience import eligible_user_ids
from surveys.services.lifecycle import _event_guard
from surveys.types import SurveyConflict

Result = TypeVar("Result")


def owned_invitation(*, invitation_id: UUID, actor: CustomUser) -> SurveyInvitation:
    invitation = (
        SurveyInvitation.objects.select_related(
            "survey__current_revision", "survey__template"
        )
        .filter(pk=invitation_id, user_id=actor.pk)
        .first()
    )
    if invitation is None:
        raise Http404
    return invitation


def can_respond(invitation: SurveyInvitation, *, now: datetime) -> bool:
    survey = invitation.survey
    if (
        invitation.submitted
        or invitation.suppressed
        or not survey.selection_active
        or survey.state != "open"
        or survey.closes_at is None
        or now >= survey.closes_at
        or survey.event_id is None
    ):
        return False
    event = Event.objects.nocache().get(pk=survey.event_id)
    return invitation.user_id in eligible_user_ids(event, audience=survey.audience)


def _retry(operation: Callable[[], Result]) -> Result:
    for attempt in range(3):
        try:
            return operation()
        except OperationalError as error:
            if connection.vendor != "sqlite" or "locked" not in str(error).lower():
                raise
            if attempt == 2:
                raise SurveyConflict("survey_busy") from error
    raise AssertionError("unreachable")


def _guard(invitation: SurveyInvitation, revision_id: UUID, now: datetime) -> bool:
    survey = invitation.survey
    if survey.event_id is not None:
        _event_guard(survey.event_id)
    return (
        EventSurvey.objects.filter(
            pk=survey.pk,
            state="open",
            selection_active=True,
            current_revision_id=revision_id,
            state_version=survey.state_version,
            closes_at__gt=now,
        ).update(state_version=F("state_version") + 1)
        == 1
    )


def _conflict(invitation: SurveyInvitation, revision_id: UUID, now: datetime) -> None:
    survey = invitation.survey
    if survey.current_revision_id != revision_id:
        raise SurveyConflict("survey_revision_changed")
    if survey.state == "paused":
        raise SurveyConflict("survey_paused")
    if survey.state != "open" or survey.closes_at is None or now >= survey.closes_at:
        raise SurveyConflict("survey_closed")
    raise SurveyConflict("survey_changed")


def _write(
    *,
    invitation_id: UUID,
    actor: CustomUser,
    revision_id: UUID,
    answers: AnswerMap,
    now: datetime,
    final: bool,
    confirmed: bool,
) -> DraftResult | SubmissionResult:
    invitation = owned_invitation(invitation_id=invitation_id, actor=actor)
    if invitation.submitted:
        if final:
            return SubmissionResult(status="already_submitted")
        raise SurveyConflict("survey_already_submitted")
    if invitation.survey.current_revision_id != revision_id:
        raise SurveyConflict("survey_revision_changed")
    if final and confirmed is not True:
        raise ValueError("survey_confirmation_required")
    parsed = validate_answers(
        QuestionnaireBody.model_validate(invitation.survey.current_revision.body),
        answers,
        partial=not final,
    )
    with transaction.atomic():
        guarded = _guard(invitation, revision_id, now)
        invitation = owned_invitation(invitation_id=invitation_id, actor=actor)
        if invitation.submitted:
            if final:
                return SubmissionResult(status="already_submitted")
            raise SurveyConflict("survey_already_submitted")
        if not guarded:
            _conflict(invitation, revision_id, now)
        if not can_respond(invitation, now=now):
            raise SurveyConflict("survey_ineligible")
        if not final:
            draft, created = SurveyDraft.objects.get_or_create(
                invitation=invitation,
                defaults={"revision_id": revision_id, "answers": parsed},
            )
            if not created:
                draft.revision_id = revision_id
                draft.answers = parsed
                draft.version += 1
                draft.save()
            return DraftResult(
                revision_id=revision_id, answers=parsed, version=draft.version
            )
        if (
            SurveyInvitation.objects.filter(
                pk=invitation.pk, user_id=actor.pk, submitted=False
            ).update(submitted=True)
            != 1
        ):
            raise SurveyConflict("survey_changed")
        survey = invitation.survey
        response = SurveyResponse.objects.create(
            survey=survey,
            revision_id=revision_id,
            answers=parsed,
            event_name=survey.event_name,
            template_title=survey.template_title,
        )
        if survey.template.export_connection_id is not None:
            queue_response_export(
                response_id=response.pk,
                connection_id=survey.template.export_connection_id,
            )
        SurveyDraft.objects.filter(invitation=invitation).delete()
        return SubmissionResult(status="submitted")


def save_draft(
    *,
    invitation_id: UUID,
    actor: CustomUser,
    revision_id: UUID,
    answers: AnswerMap,
    now: datetime,
) -> DraftResult:
    result = _retry(
        lambda: _write(
            invitation_id=invitation_id,
            actor=actor,
            revision_id=revision_id,
            answers=answers,
            now=now,
            final=False,
            confirmed=False,
        )
    )
    assert isinstance(result, DraftResult)
    return result


def submit_response(
    *,
    invitation_id: UUID,
    actor: CustomUser,
    revision_id: UUID,
    answers: AnswerMap,
    confirmed: bool,
    now: datetime,
) -> SubmissionResult:
    result = _retry(
        lambda: _write(
            invitation_id=invitation_id,
            actor=actor,
            revision_id=revision_id,
            answers=answers,
            now=now,
            final=True,
            confirmed=confirmed,
        )
    )
    assert isinstance(result, SubmissionResult)
    return result
