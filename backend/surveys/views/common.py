from collections.abc import Callable
from functools import wraps
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from pydantic import ValidationError
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from surveys.api_schemas import SurveyEmpty, SurveyPageQuery
from surveys.delivery.export import ExportHold
from surveys.serializers.results import safe_reason
from surveys.types import SurveyConflict
from surveys.views.respondent import private_response


def survey_endpoint(
    methods: list[str],
) -> Callable[[Callable[..., Response]], Callable[..., Response]]:
    def decorate(view: Callable[..., Response]) -> Callable[..., Response]:
        @wraps(view)
        def handle(request: Request, *args: Any, **kwargs: Any) -> Response:
            try:
                return view(request, *args, **kwargs)
            except Http404:
                return private_response({"code": "not_found"}, status=404)
            except SurveyConflict as error:
                return private_response({"code": str(error)}, status=409)
            except ExportHold as error:
                return private_response({"code": safe_reason(error.code)}, status=409)
            except (ValidationError, DjangoValidationError, ValueError):
                return private_response({"code": "survey_invalid_request"}, status=400)

        return api_view(methods)(permission_classes([IsAuthenticated])(handle))

    return decorate


def empty_query(request: Request) -> None:
    SurveyEmpty.model_validate(dict(request.query_params))


def page_query(request: Request) -> SurveyPageQuery:
    if any(len(request.query_params.getlist(key)) != 1 for key in request.query_params):
        raise ValueError("duplicate_query")
    return SurveyPageQuery.model_validate(request.query_params.dict())
