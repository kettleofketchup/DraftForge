"""Test endpoint for the on-behalf signup E2E spec (TEST=true only).

POST /api/tests/on-behalf-signups/reset/ rebuilds org 99's members and event
(tests.populate.on_behalf_signups) and returns their pks.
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
from tests.populate.on_behalf_signups import (
    on_behalf_signups_test_data,
    populate_on_behalf_signups_data,
)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_on_behalf_signups(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)
    populate_on_behalf_signups_data(force=True)
    return Response(on_behalf_signups_test_data())
