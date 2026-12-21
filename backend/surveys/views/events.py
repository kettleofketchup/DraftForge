from uuid import UUID

from django.http import Http404
from django.utils import timezone
from rest_framework.request import Request
from rest_framework.response import Response

from events.models import Event
from surveys.api_schemas import (
    EventRevisionBody,
    EventSelectionBody,
    EventSurveysResult,
    FutureInvitationsBody,
    SurveyEmpty,
)
from surveys.models import (
    EventSurvey,
    EventSurveySelection,
    EventSurveySelectionState,
    SurveyTemplate,
)
from surveys.serializers.admin import instance_result, require_access
from surveys.services.lifecycle import (
    close_survey,
    set_event_selection,
    set_future_invitations,
)
from surveys.services.results import accessible_survey
from surveys.services.templates import publish_event_revision
from surveys.views.common import empty_query, survey_endpoint
from surveys.views.respondent import private_response


def event_result(event: Event) -> EventSurveysResult:
    guard = EventSurveySelectionState.objects.filter(event=event).first()
    locked = guard is not None and guard.delivery_started
    if locked:
        selected = EventSurvey.objects.filter(
            event=event, selection_active=True
        ).values_list("template_id", flat=True)
    elif guard is not None and guard.explicit_selection:
        selected = EventSurveySelection.objects.filter(
            event=event, selected=True
        ).values_list("template_id", flat=True)
    else:
        selected = SurveyTemplate.objects.filter(
            organization_id=event.organization_id,
            enabled=True,
            default_selected=True,
            archived=False,
        ).values_list("pk", flat=True)
    return EventSurveysResult(
        event_id=event.pk,
        template_ids=sorted(selected),
        selection_editable=not locked,
        selection_lock_reason="delivery_started" if locked else None,
        surveys=[
            instance_result(row)
            for row in EventSurvey.objects.filter(event=event)
            .select_related("current_revision")
            .order_by("pk")
        ],
    )


@survey_endpoint(["GET", "PUT"])
def event_surveys(request: Request, event_id: int) -> Response:
    event = Event.objects.nocache().filter(pk=event_id).first()
    if event is None:
        raise Http404
    require_access(
        organization_id=event.organization_id,
        actor=request.user,
        admin=request.method == "PUT",
    )
    empty_query(request)
    if request.method == "PUT":
        payload = EventSelectionBody.model_validate(request.data)
        set_event_selection(
            event_id=event_id,
            template_ids=frozenset(payload.template_ids),
            actor=request.user,
            now=timezone.now(),
        )
    return private_response(event_result(event).model_dump(mode="json"))


@survey_endpoint(["POST"])
def survey_revision(request: Request, survey_id: UUID) -> Response:
    accessible_survey(survey_id=survey_id, actor=request.user, admin=True)
    empty_query(request)
    payload = EventRevisionBody.model_validate(request.data)
    survey = publish_event_revision(
        survey_id=survey_id,
        actor=request.user,
        body=payload.questionnaire,
        expected_revision=payload.expected_revision,
        semantic_change_ids=payload.semantic_change_ids,
    )
    return private_response(instance_result(survey).model_dump(mode="json"))


@survey_endpoint(["POST"])
def survey_close(request: Request, survey_id: UUID) -> Response:
    accessible_survey(survey_id=survey_id, actor=request.user, admin=True)
    empty_query(request)
    SurveyEmpty.model_validate(request.data)
    close_survey(survey_id=survey_id, actor=request.user, now=timezone.now())
    survey = accessible_survey(survey_id=survey_id, actor=request.user, admin=True)
    return private_response(instance_result(survey).model_dump(mode="json"))


@survey_endpoint(["PATCH"])
def survey_invitations(request: Request, survey_id: UUID) -> Response:
    accessible_survey(survey_id=survey_id, actor=request.user, admin=True)
    empty_query(request)
    payload = FutureInvitationsBody.model_validate(request.data)
    set_future_invitations(
        survey_id=survey_id,
        actor=request.user,
        enabled=payload.enabled,
        now=timezone.now(),
    )
    survey = accessible_survey(survey_id=survey_id, actor=request.user, admin=True)
    return private_response(instance_result(survey).model_dump(mode="json"))
