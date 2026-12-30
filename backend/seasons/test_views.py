from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from common.utils import isTestEnvironment
from tests.data.seasons import DEMO_SCENARIOS, SCENARIOS
from tests.populate.seasons import reset_season_scenario


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_season(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response(status=404)
    scenario = request.data.get("scenario")
    if not isinstance(scenario, str) or scenario not in SCENARIOS + DEMO_SCENARIOS:
        return Response({"code": "unknown_season_scenario"}, status=400)
    return Response(reset_season_scenario(scenario))
