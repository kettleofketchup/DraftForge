"""Test endpoint for the roster configuration E2E spec (TEST=true only).

POST /api/tests/roster-config/reset/ rebuilds org 103's series, event and event
defaults (tests.populate.roster_config) and returns their pks.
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
from tests.populate.roster_config import (
    populate_roster_config_data,
    roster_config_test_data,
)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_roster_config(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)
    populate_roster_config_data(force=True)
    return Response(roster_config_test_data())
