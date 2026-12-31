from typing import TypeVar

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError
from rest_framework.request import Request

from seasons import errors

Body = TypeVar("Body", bound=BaseModel)


def parse_body(model: type[Body], request: Request) -> Body:
    if not isinstance(request.data, dict):
        raise errors.season_error(errors.INVALID_REQUEST, "Expected a JSON object.")
    try:
        return model.model_validate(request.data)
    except PydanticValidationError as exc:
        raise errors.from_pydantic(exc) from exc


def parse_result_body(model: type[Body], request: Request) -> Body:
    if not isinstance(request.data, dict):
        raise errors.season_error(errors.INVALID_RESULT, "Expected a JSON object.")
    try:
        return model.model_validate(request.data)
    except PydanticValidationError as exc:
        first = exc.errors(include_url=False, include_input=False)[0]
        raise errors.season_error(errors.INVALID_RESULT, str(first["msg"])) from exc
