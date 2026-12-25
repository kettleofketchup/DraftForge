from collections.abc import Callable
from typing import TypeVar

from django.utils import timezone
from pydantic import BaseModel, ValidationError
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.request import Request
from rest_framework.response import Response

from common.internal_api.auth import InternalServiceAuth, IsInternalService
from surveys.delivery.dm import authorize_survey_dm, finalize_survey_dm, plan_survey_dms
from surveys.delivery.export import dispatch_exports
from surveys.internal_schemas import (
    SurveyBatchBody,
    SurveyClaimBinding,
    SurveyExportBatchBody,
)
from surveys.services.scheduler import reconcile_due_surveys
from surveys.types import SurveyConflict

Body = TypeVar("Body", bound=BaseModel)


def _run(
    request: Request, schema: type[Body], operation: Callable[[Body], dict[str, object]]
) -> Response:
    try:
        body = schema.model_validate(request.data)
    except ValidationError:
        response = Response({"error": "invalid_request"}, status=400)
    else:
        try:
            response = Response(operation(body))
        except SurveyConflict:
            response = Response({"error": "survey_busy"}, status=409)
    response["Cache-Control"] = "no-store, private"
    return response


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def reconcile(request: Request) -> Response:
    return _run(
        request,
        SurveyBatchBody,
        lambda body: {
            "reconciled": reconcile_due_surveys(now=timezone.now(), limit=body.limit)
        },
    )


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def dm_plan(request: Request) -> Response:
    return _run(
        request,
        SurveyBatchBody,
        lambda body: {
            "plans": [
                plan.model_dump(mode="json")
                for plan in plan_survey_dms(now=timezone.now(), limit=body.limit)
            ]
        },
    )


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def dm_authorize(request: Request) -> Response:
    return _run(
        request,
        SurveyClaimBinding,
        lambda body: {
            "authorized": authorize_survey_dm(**body.model_dump(), now=timezone.now())
        },
    )


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def dm_finalize(request: Request) -> Response:
    return _run(
        request,
        SurveyClaimBinding,
        lambda body: finalize_survey_dm(
            **body.model_dump(), now=timezone.now()
        ).model_dump(mode="json"),
    )


@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def export_dispatch(request: Request) -> Response:
    return _run(
        request,
        SurveyExportBatchBody,
        lambda body: {
            "dispatched": dispatch_exports(now=timezone.now(), limit=body.limit)
        },
    )
