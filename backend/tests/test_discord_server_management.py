"""TEST-only endpoints for the isolated server-management settings fixture."""

from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.urls import path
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
from discordbot.permissions.reader import invalidate_guild_snapshots
from discordbot.server_management import discord_api
from discordbot.server_management.fake import FAKE_TTL_S
from discordbot.server_management.tasks import run_org_sync
from tests.data.discord_server_management import (
    DSM_GUILD_ID,
    DSM_ORG,
    DSM_SCENARIO_NAMES,
    dsm_permission_scenario,
)
from tests.dsm_fixture import (
    FIXTURE_KEY,
    dsm_test_data,
    reset_discord_server_management_data,
    seed_listing_caches,
    set_dsm_scenario,
)
from tests.dsm_inprocess_client import InProcessClient


def _allowed(request: Request) -> bool:
    return settings.TEST and isTestEnvironment(request)


def _not_found() -> Response:
    return Response({"detail": "Not Found"}, status=404)


def _fake_state() -> dict[str, Any] | None:
    return cache.get(f"dsm_fake_guild:{DSM_GUILD_ID}")


def _mirror_fake() -> None:
    scenario = _fake_state()
    if scenario:
        cache.set(FIXTURE_KEY, dsm_permission_scenario(scenario), timeout=FAKE_TTL_S)
        invalidate_guild_snapshots(DSM_GUILD_ID)
        seed_listing_caches()


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def dsm_data(request: Request) -> Response:
    if not _allowed(request):
        return _not_found()
    return Response(dsm_test_data())


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def dsm_reset(request: Request) -> Response:
    if not _allowed(request):
        return _not_found()
    body = request.data if isinstance(request.data, dict) else {}
    reset_discord_server_management_data(enabled=body.get("enabled", True) is not False)
    return Response(dsm_test_data())


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def dsm_set_scenario(request: Request) -> Response:
    if not _allowed(request):
        return _not_found()
    name = request.data.get("scenario") if isinstance(request.data, dict) else None
    if not isinstance(name, str) or name not in DSM_SCENARIO_NAMES:
        return Response({"error": "Unknown server management scenario"}, status=400)
    set_dsm_scenario(name)
    return Response(dsm_test_data())


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def dsm_run_pending(request: Request) -> Response:
    if not _allowed(request):
        return _not_found()
    body = request.data if isinstance(request.data, dict) else {}
    if body.get("org_sync") is not True or set(body) != {"org_sync"}:
        return Response({"error": "org_sync required"}, status=400)
    run_org_sync(DSM_ORG.pk, "manual", client=InProcessClient(), api=discord_api)
    _mirror_fake()
    return Response({"data": dsm_test_data()})


urlpatterns = [
    path("data/", dsm_data, name="test-dsm-data"),
    path("reset/", dsm_reset, name="test-dsm-reset"),
    path("scenario/", dsm_set_scenario, name="test-dsm-scenario"),
    path("run-pending/", dsm_run_pending, name="test-dsm-run-pending"),
]
