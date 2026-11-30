from typing import Any
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from django.urls import include, path
from rest_framework.test import APITestCase

from app.models import CustomUser
from discordbot.models import DiscordServerManagement
from discordbot.server_management import jobs
from discordbot.server_management.constants import DEFAULT_STAFF_ALLOW, scope_job_key
from tests.data.discord_server_management import DSM_CATEGORY_ID, DSM_GUILD_ID
from tests.dsm_fixture import reset_discord_server_management_data
from tests.dsm_inprocess_client import InProcessClient

LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "dsm-fixture",
    }
}
BASE = "/api/tests/discord-server-management/"


urlpatterns = [
    path("api/tests/", include("tests.urls")),
    path("", include("backend.urls")),
]


@override_settings(
    TEST=True,
    DEBUG=True,
    CACHES=LOCMEM,
    INTERNAL_SERVICE_TOKEN="fixture-token",
    ROOT_URLCONF=__name__,
)
class DiscordServerManagementFixtureTest(APITestCase):
    def setUp(self) -> None:
        cache.clear()
        self.addCleanup(cache.clear)
        publish = patch("discordbot.server_management.views_team_channels.publish_task")
        publish.start()
        self.addCleanup(publish.stop)
        reset_discord_server_management_data()
        self.data = self.client.get(BASE + "data/").json()
        self.client.force_authenticate(
            CustomUser.objects.get(pk=self.data["users"]["admin"])
        )
        self.channels = (
            f"/api/discord/tournaments/{self.data['tournament_pk']}/discord-channels/"
        )

    def create(self, endpoint: str | None = None) -> str:
        response = self.client.post(
            endpoint or self.channels,
            {"category_id": DSM_CATEGORY_ID, "create_lobby": False},
            format="json",
        )
        self.assertEqual(response.status_code, 202, response.content)
        return response.json()["job_id"]

    def drain(self, **body: Any) -> Any:
        response = self.client.post(BASE + "run-pending/", body, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_run_pending_drains_create_job(self) -> None:
        job_id = self.create()
        result = self.drain(job_id=job_id)
        self.assertEqual(result["state"], "done", result)
        self.assertIsNone(
            cache.get(scope_job_key("tournament", self.data["tournament_pk"]))
        )
        second = self.create()
        self.assertNotEqual(second, job_id)
        self.assertEqual(self.drain(job_id=second)["state"], "done")

    def test_run_pending_runs_org_sync(self) -> None:
        self.drain(org_sync=True)
        row = DiscordServerManagement.objects.get(organization_id=self.data["org_pk"])
        self.assertEqual(row.sync_state, "partial")
        self.assertEqual(
            {b["code"] for b in row.last_sync_summary["blockers"]},
            {"manage_permissions_requires_overwrite"},
        )
        self.assertEqual(row.last_sync_summary["added"], 2)
        writes = self.client.get(BASE + "data/").json()["fake_writes"]
        self.assertTrue(
            any(
                w["method"] == "PUT"
                and "/members/" in w["path"]
                and "/roles/" in w["path"]
                for w in writes
            ),
            writes,
        )

    def test_run_pending_other_job_untouched(self) -> None:
        first = self.create()
        second = self.create(
            f"/api/discord/events/{self.data['event_pk']}/discord-channels/"
        )
        self.drain(job_id=first)
        self.assertEqual(jobs.get_job(second)["state"], "queued")
        self.assertEqual(
            cache.get(scope_job_key("event", self.data["event_pk"])), second
        )

    def test_run_pending_rejects_foreign_job(self) -> None:
        foreign = jobs.create_job("remove", 999, None, scope=("event", 999))
        response = self.client.post(
            BASE + "run-pending/", {"job_id": foreign}, format="json"
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(jobs.get_job(foreign)["state"], "queued")

    def test_inprocess_client_matches_internal_views(self) -> None:
        self.client.force_authenticate(None)
        self.client.credentials(HTTP_X_INTERNAL_TOKEN="fixture-token")
        response = self.client.get(
            f"/api/internal/discord/server-management/orgs/{self.data['org_pk']}/plan/"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            InProcessClient()
            .fetch_sync_plan(self.data["org_pk"])
            .model_dump(mode="json"),
            response.json(),
        )

    def test_reset_restores_permissions(self) -> None:
        DiscordServerManagement.objects.filter(
            organization_id=self.data["org_pk"]
        ).update(staff_permissions="0")
        response = self.client.post(BASE + "reset/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        row = DiscordServerManagement.objects.get(organization_id=self.data["org_pk"])
        self.assertEqual(row.staff_allow(), DEFAULT_STAFF_ALLOW)

    def test_scenarios_are_isolated(self) -> None:
        unrelated = "discord_perm_fixture:900000000000000070"
        cache.set(unrelated, {"keep": True})
        response = self.client.post(
            BASE + "scenario/", {"scenario": "missing_manage_roles"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(cache.get(unrelated), {"keep": True})
        self.assertIsNotNone(cache.get(f"dsm_fake_guild:{DSM_GUILD_ID}"))

    def test_endpoints_404_outside_test_mode(self) -> None:
        for setting, env in ((False, True), (True, False)):
            with (
                override_settings(TEST=setting),
                patch(
                    "tests.test_discord_server_management.isTestEnvironment",
                    return_value=env,
                ),
            ):
                for path, method in (
                    ("data/", "get"),
                    ("reset/", "post"),
                    ("scenario/", "post"),
                    ("run-pending/", "post"),
                ):
                    response = getattr(self.client, method)(BASE + path)
                    self.assertEqual(response.status_code, 404, path)
