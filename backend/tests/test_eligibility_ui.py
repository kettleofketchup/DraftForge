"""Test endpoints for the event eligibility UI E2E spec (TEST=true only).

GET /api/tests/eligibility-ui/data/ returns the seeded scenario pks
(tests.populate.eligibility_ui). POST /api/tests/eligibility-ui/reset/
rebuilds only this feature's users and events, then returns the same lookup.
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
from tests.populate.eligibility_ui import (
    eligibility_ui_test_data,
    populate_eligibility_ui_data,
)


def _not_found() -> Response:
    return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def eligibility_ui_data(request: Request) -> Response:
    if not isTestEnvironment(request):
        return _not_found()
    return Response(eligibility_ui_test_data())


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_eligibility_ui(request: Request) -> Response:
    if not isTestEnvironment(request):
        return _not_found()
    populate_eligibility_ui_data(force=True)
    return Response(eligibility_ui_test_data())
