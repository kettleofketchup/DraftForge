from typing import Any
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from django.urls import include, path
from rest_framework.test import APITestCase
from social_django.models import UserSocialAuth

from app.models import CustomUser
from discordbot.models import DiscordServerManagement
from discordbot.server_management.constants import DEFAULT_STAFF_ALLOW
from tests.data.discord_server_management import (
    DSM_ADOPT_ROLE_ID,
    DSM_GUILD_ID,
    DSM_VOICE_IDS,
)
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
        reset_discord_server_management_data()
        self.data = self.client.get(BASE + "data/").json()
        self.client.force_authenticate(
            CustomUser.objects.get(pk=self.data["users"]["admin"])
        )

    def drain(self, **body: Any) -> Any:
        response = self.client.post(BASE + "run-pending/", body, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_run_pending_runs_org_sync(self) -> None:
        self.drain(org_sync=True)
        row = DiscordServerManagement.objects.get(organization_id=self.data["org_pk"])
        self.assertEqual(row.sync_state, "partial")
        self.assertEqual(
            {b["code"] for b in row.last_sync_summary["blockers"]},
            {"manage_permissions_requires_overwrite"},
        )
        self.assertEqual(row.last_sync_summary["added"], 3)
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

    def test_fixture_requires_verified_discord_link_for_adoption(self) -> None:
        endpoint = (
            f"/api/discord/organizations/{self.data['org_pk']}/server-management/roles/"
        )
        body = {"which": "staff", "mode": "adopt", "role_id": DSM_ADOPT_ROLE_ID}
        response = self.client.post(endpoint, body, format="json")
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["code"], "confirm_required")
        UserSocialAuth.objects.filter(user_id=self.data["users"]["admin"]).delete()
        response = self.client.post(endpoint, {**body, "confirm": True}, format="json")
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["code"], "discord_account_unverified")
        self.assertEqual(self.client.get(BASE + "data/").json()["fake_writes"], [])

    def test_fixture_site_admin_and_staff_cannot_write(self) -> None:
        endpoint = (
            f"/api/discord/organizations/{self.data['org_pk']}/server-management/"
        )
        for role in ("staff", "site_admin"):
            self.client.force_authenticate(
                CustomUser.objects.get(pk=self.data["users"][role])
            )
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 200, response.content)
            self.assertFalse(response.json()["viewer"]["can_manage"])
            response = self.client.patch(endpoint, {"enabled": False}, format="json")
            self.assertEqual(response.status_code, 403, response.content)
            self.assertEqual(response.json()["code"], "not_permitted")

    def test_private_child_requires_explicit_include(self) -> None:
        response = self.client.post(
            BASE + "scenario/", {"scenario": "private_child"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        endpoint = (
            f"/api/discord/organizations/{self.data['org_pk']}/server-management/"
        )
        category = self.client.get(endpoint).json()["categories"][0]
        self.assertEqual(
            [c["id"] for c in category["excluded_channels"]], [DSM_VOICE_IDS[1]]
        )
        response = self.client.post(
            endpoint + f"categories/{category['id']}/include/",
            {"channel_id": DSM_VOICE_IDS[1]},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["categories"][0]["excluded_channels"], [])
        row = DiscordServerManagement.objects.get(organization_id=self.data["org_pk"])
        self.assertEqual(
            row.categories.get(pk=category["id"]).approved_private_channel_ids,
            [DSM_VOICE_IDS[1]],
        )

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
