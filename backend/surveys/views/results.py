from uuid import UUID

from rest_framework.request import Request
from rest_framework.response import Response

from surveys.services.results import deliveries_for, results_for, summary_for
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
