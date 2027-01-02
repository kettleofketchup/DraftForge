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
from tests.populate.seasons import DEMO_STEPS, apply_demo_step, reset_season_scenario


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


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def demo_step(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response(status=404)
    scenario = request.data.get("scenario")
    step = request.data.get("step")
    if (
        not isinstance(scenario, str)
        or not isinstance(step, str)
        or (scenario, step) not in DEMO_STEPS
    ):
        return Response({"code": "unknown_season_demo_step"}, status=400)
    return Response(apply_demo_step(scenario, step))
