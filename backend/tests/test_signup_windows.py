"""Test endpoint for the sign-up window E2E spec (TEST=true only).

POST /api/tests/signup-windows/reset/ rebuilds org 94's users and events
(tests.populate.signup_windows) and returns their pks.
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
from tests.populate.signup_windows import (
    populate_signup_windows_data,
    signup_windows_test_data,
)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_signup_windows(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)
    populate_signup_windows_data()
    return Response(signup_windows_test_data())
