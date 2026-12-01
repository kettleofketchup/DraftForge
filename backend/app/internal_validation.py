"""Request validation shared by internal API views."""

from collections.abc import Mapping
from typing import Any

from rest_framework import status
from rest_framework.response import Response


def validate_required(data: Mapping[str, Any], fields: list[str]) -> Response | None:
    """Return error Response if required fields are missing, else None."""
    missing = [f for f in fields if f not in data]
    if missing:
        return Response(
            {"error": f"Missing required fields: {missing}"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return None
