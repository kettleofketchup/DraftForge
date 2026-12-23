"""Test endpoint for the staff placement override E2E spec (TEST=true only).

POST /api/tests/staff-placement/reset/ rebuilds org 97's users and event
(tests.populate.staff_placement) and returns their pks.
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
from tests.populate.staff_placement import (
    populate_staff_placement_data,
    staff_placement_test_data,
)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_staff_placement(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)
    populate_staff_placement_data(force=True)
    return Response(staff_placement_test_data())
