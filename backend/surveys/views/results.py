from uuid import UUID

from django.http import Http404
from django.utils import timezone
from rest_framework.request import Request
from rest_framework.response import Response

from surveys.api_schemas import ResumeSurveyExportBody, SurveyMutationResult
from surveys.delivery.export import resume_export
from surveys.models import SurveyExport
from surveys.services.results import (
    accessible_survey,
    deliveries_for,
    results_for,
    summary_for,
)
from surveys.views.common import empty_query, page_query, survey_endpoint
from surveys.views.respondent import private_response


@survey_endpoint(["GET"])
def survey_results(request: Request, survey_id: UUID) -> Response:
    query = page_query(request)
    result = results_for(survey_id=survey_id, actor=request.user, **query.model_dump())
    return private_response(result.model_dump(mode="json"))


@survey_endpoint(["GET"])
def survey_summary(request: Request, survey_id: UUID) -> Response:
    empty_query(request)
    result = summary_for(survey_id=survey_id, actor=request.user)
    return private_response(result.model_dump(mode="json"))


@survey_endpoint(["GET"])
def survey_deliveries(request: Request, survey_id: UUID) -> Response:
    query = page_query(request)
    result = deliveries_for(
        survey_id=survey_id, actor=request.user, **query.model_dump()
    )
    return private_response(result.model_dump(mode="json"))


@survey_endpoint(["POST"])
def survey_delivery_resume(
    request: Request, survey_id: UUID, delivery_id: UUID
) -> Response:
    accessible_survey(survey_id=survey_id, actor=request.user, admin=True)
    empty_query(request)
    if not SurveyExport.objects.filter(
        delivery_id=delivery_id, response__survey_id=survey_id
    ).exists():
        raise Http404
    payload = ResumeSurveyExportBody.model_validate(request.data)
    resume_export(
        delivery_id=delivery_id,
        actor=request.user,
        expected_config_version=payload.expected_config_version,
        now=timezone.now(),
    )
    return private_response(SurveyMutationResult().model_dump(mode="json"))
