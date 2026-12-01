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
from tests.data.surveys import SCENARIOS
from tests.populate.surveys import advance_survey_scenario, reset_survey_scenario


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_survey(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response(status=404)
    scenario = request.data.get("scenario")
    if not isinstance(scenario, str) or scenario not in SCENARIOS:
        return Response({"code": "unknown_survey_scenario"}, status=400)
    action = request.data.get("action", "reset")
    if action == "reset":
        return Response(reset_survey_scenario(scenario))
    if not isinstance(action, str):
        return Response({"code": "unknown_survey_action"}, status=400)
    try:
        return Response(advance_survey_scenario(scenario, action))
    except ValueError as error:
        return Response({"code": str(error)}, status=400)
