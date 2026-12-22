"""Test endpoints for the Steam ID and proof E2E spec (TEST=true only).

GET /api/tests/proof-requirements/data/ returns the seeded pks
(tests.populate.proof_requirements). POST /api/tests/proof-requirements/reset/
rebuilds only this feature's users, profiles and events, then returns the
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
from tests.populate.proof_requirements import (
    populate_proof_requirements_data,
    proof_requirements_test_data,
)


def _not_found() -> Response:
    return Response({"detail": "Not Found"}, status=status.HTTP_404_NOT_FOUND)


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def proof_requirements_data(request: Request) -> Response:
    if not isTestEnvironment(request):
        return _not_found()
    return Response(proof_requirements_test_data())


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_proof_requirements(request: Request) -> Response:
    if not isTestEnvironment(request):
        return _not_found()
    populate_proof_requirements_data(force=True)
    return Response(proof_requirements_test_data())
