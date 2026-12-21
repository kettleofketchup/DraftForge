"""Test endpoints for the RSVP restriction E2E spec (TEST=true only).

GET /api/tests/rsvp-restrictions/data/ returns the seeded pks
(tests.populate.rsvp_restrictions). POST /api/tests/rsvp-restrictions/reset/
rebuilds only this feature's users, restrictions and event, then returns the
same lookup.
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
from tests.populate.rsvp_restrictions import (
    populate_rsvp_restrictions_data,
    rsvp_restrictions_test_data,
)


def _not_found() -> Response:
    return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def rsvp_restrictions_data(request: Request) -> Response:
    if not isTestEnvironment(request):
        return _not_found()
    return Response(rsvp_restrictions_test_data())


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_rsvp_restrictions(request: Request) -> Response:
    if not isTestEnvironment(request):
        return _not_found()
    populate_rsvp_restrictions_data(force=True)
    return Response(rsvp_restrictions_test_data())
