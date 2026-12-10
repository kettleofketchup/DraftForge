"""TEST-only endpoints for the isolated server-management settings fixture."""

from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.urls import path
from django.utils import timezone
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
from discordbot.models import DiscordManagedCategory, DiscordManagedChannel
from discordbot.permissions.reader import invalidate_guild_snapshots
from discordbot.server_management import channels_service, discord_api, jobs
from discordbot.server_management.channel_tasks import run_create, run_remove
from discordbot.server_management.fake import FAKE_TTL_S
from discordbot.server_management.internal_schemas_channels import (
    OccupancyChannel,
    OccupancyReport,
)
from discordbot.server_management.move_tasks import run_move
from discordbot.server_management.tasks import run_org_sync
from discordbot.server_management.views_team_channels import job_status
from tests.data.discord_server_management import (
    DSM_BOT_ID,
    DSM_CATEGORY_ID,
    DSM_EVENT_PK,
    DSM_GUILD_ID,
    DSM_ORG,
    DSM_SCENARIO_NAMES,
    DSM_TOURNAMENT,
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


def _report_occupancy() -> None:
    """Fresh voice presence as the bot reports it for cleanup, bots included."""
    scenario = _fake_state()
    if not scenario:
        return
    by_channel: dict[str, list[str]] = {
        str(c["id"]): [] for c in scenario["channels"] if c["type"] == 2
    }
    for user_id, channel_id in scenario["voice_states"].items():
        by_channel.setdefault(str(channel_id), []).append(str(user_id))
    channels_service.store_occupancy(
        OccupancyReport(
            guild_id=DSM_GUILD_ID,
            channels=[
                OccupancyChannel(channel_id=c, member_ids=m)
                for c, m in by_channel.items()
            ],
        ),
        timezone.now(),
    )


def _mirror_fake() -> None:
    scenario = _fake_state()
    if scenario:
        cache.set(FIXTURE_KEY, dsm_permission_scenario(scenario), timeout=FAKE_TTL_S)
        invalidate_guild_snapshots(DSM_GUILD_ID)
        seed_listing_caches()


def _run_job(entry: dict[str, Any]) -> None:
    """Drain one queued fixture job through the worker code and internal views."""
    client = InProcessClient()
    job_id, kind = entry["job_id"], entry["kind"]
    scope_kind, scope_id = entry["scope"][0], int(entry["scope"][1])
    if kind == "create":
        claims = DiscordManagedChannel.objects.filter(
            channels_service.scope_filter((scope_kind, scope_id)),
            state="creating",
            channel_id__isnull=True,
        )
        parent = (
            claims.values_list("parent_id", flat=True).first()
            or channels_service.scope_category_channel_id((scope_kind, scope_id))
            or DSM_CATEGORY_ID
        )
        run_create(
            job_id,
            scope_kind,
            scope_id,
            parent,
            list(claims.values_list("pk", flat=True)),
            claims.filter(kind="lobby_voice").exists(),
            client=client,
            api=discord_api,
        )
    elif kind == "remove":
        run_remove(
            job_id, scope_kind, scope_id, False, None, client=client, api=discord_api
        )
    else:
        direction = "to_teams" if kind == "move_to_teams" else "to_lobby"
        run_move(
            job_id, (scope_kind, scope_id), direction, client=client, api=discord_api
        )
    jobs.release_scope_lock((scope_kind, scope_id), job_id)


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
    if name == "no_lobby":
        DiscordManagedCategory.objects.filter(
            management__organization_id=DSM_ORG.pk,
            guild_id=DSM_GUILD_ID,
        ).update(lobby_channel_id=None)
    return Response(dsm_test_data())


@csrf_exempt
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def dsm_run_pending(request: Request) -> Response:
    if not _allowed(request):
        return _not_found()
    body = request.data if isinstance(request.data, dict) else {}
    scenario = _fake_state()
    if not scenario or scenario.get("bot_id") != DSM_BOT_ID:
        return _not_found()
    if body == {"org_sync": True}:
        run_org_sync(DSM_ORG.pk, "manual", client=InProcessClient(), api=discord_api)
        _mirror_fake()
        return Response({"data": dsm_test_data()})
    if set(body) != {"job_id"} or not isinstance(body["job_id"], str):
        return Response({"error": "job_id or org_sync required"}, status=400)
    entry = jobs.get_job(body["job_id"])
    fixture_scopes = (["tournament", DSM_TOURNAMENT.pk], ["event", DSM_EVENT_PK])
    if (
        entry is None
        or entry.get("org_id") != DSM_ORG.pk
        or entry.get("guild_id") != DSM_GUILD_ID
        or entry.get("scope") not in fixture_scopes
    ):
        return _not_found()
    if entry["state"] == "queued":
        _report_occupancy()
        _run_job(entry)
    _mirror_fake()
    return Response(
        job_status(jobs.get_job(body["job_id"]) or entry).model_dump(mode="json")
    )


urlpatterns = [
    path("data/", dsm_data, name="test-dsm-data"),
    path("reset/", dsm_reset, name="test-dsm-reset"),
    path("scenario/", dsm_set_scenario, name="test-dsm-scenario"),
    path("run-pending/", dsm_run_pending, name="test-dsm-run-pending"),
]
