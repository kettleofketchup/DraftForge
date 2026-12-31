"""Test endpoints for the organization theme E2E specs (TEST=true only).

GET /api/tests/org-theme/data/ returns the seeded pks (tests.populate.org_theme).
POST /api/tests/org-theme/reset/ restores the editor organization's theme, and
nothing else, then returns the same lookup.
"""

from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from common.utils import isTestEnvironment
from tests.populate.org_theme import org_theme_test_data, reset_editor_org_theme


def _not_found() -> Response:
    return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def org_theme_data(request: Request) -> Response:
    if not isTestEnvironment(request):
        return _not_found()
    return Response(org_theme_test_data())


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_org_theme(request: Request) -> Response:
    if not isTestEnvironment(request):
        return _not_found()
    reset_editor_org_theme()
    return Response(org_theme_test_data())
