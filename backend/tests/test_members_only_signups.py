"""Test endpoint for the members-only signup E2E spec (TEST=true only).

POST /api/tests/members-only-signups/reset/ rebuilds org 96's users and event
(tests.populate.members_only_signups) and returns their pks.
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
from tests.populate.members_only_signups import (
    members_only_signups_test_data,
    populate_members_only_signups_data,
)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_members_only_signups(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)
    populate_members_only_signups_data(force=True)
    return Response(members_only_signups_test_data())
