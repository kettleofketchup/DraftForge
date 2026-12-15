"""Test-only bridge for the isolated promotion credit browser flows."""

from django.contrib.auth import login
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from app.models import CustomUser
from common.utils import isTestEnvironment
from tests.data.org_promotion_credit import CREDIT_ROLE_USERS
from tests.populate.org_promotion_credit import (
    age_org_promotion_credit_imports,
    org_promotion_credit_state,
    reset_org_promotion_credit_data,
)


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def login_org_promotion_credit(request: Request, role: str) -> Response:
    if not isTestEnvironment(request):
        return Response(status=404)
    data = CREDIT_ROLE_USERS.get(role)
    if data is None:
        return Response(status=400)
    user = CustomUser.objects.get(pk=data.pk)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return Response({"success": True, "user": {"pk": user.pk}})


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def reset_org_promotion_credit(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response(status=404)
    return Response(reset_org_promotion_credit_data())


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def state_org_promotion_credit(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response(status=404)
    return Response(org_promotion_credit_state())


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def age_org_promotion_credit(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response(status=404)
    age_org_promotion_credit_imports()
    return Response({"success": True})
