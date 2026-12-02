from collections.abc import Callable
from typing import TypeVar

from django.db import OperationalError, connection

from surveys.types import SurveyConflict

Result = TypeVar("Result")


def retry_locked(operation: Callable[[], Result]) -> Result:
    for attempt in range(3):
        try:
            return operation()
        except OperationalError as error:
            if connection.vendor != "sqlite" or "locked" not in str(error).lower():
                raise
            if attempt == 2:
                raise SurveyConflict("survey_busy") from error
    raise AssertionError("unreachable")
