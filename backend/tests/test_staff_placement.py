"""Test endpoint for the staff placement override E2E spec (TEST=true only).

POST /api/tests/staff-placement/reset/ rebuilds org 97's users and events
(tests.populate.staff_placement) and returns their pks. An optional
{"policy": "silent"|"confirm"|"block"} sets the org's staff override policy
(default silent) with every warning code on.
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
from org.settings_constants import StaffOverridePolicy
from org.settings_service import validate_policy
from tests.populate.staff_placement import (
    populate_staff_placement_data,
    reset_staff_override_policy,
    staff_placement_test_data,
)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_staff_placement(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)
    try:
        policy = validate_policy(request.data.get("policy", StaffOverridePolicy.SILENT))
    except ValueError as error:
        return Response({"error": str(error)}, status=status.HTTP_400_BAD_REQUEST)
    populate_staff_placement_data(force=True)
    reset_staff_override_policy(policy)
    return Response(staff_placement_test_data())
