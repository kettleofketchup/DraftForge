from typing import Any
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from django.urls import include, path
from rest_framework.test import APITestCase
from social_django.models import UserSocialAuth

from app.models import CustomUser
from discordbot.models import DiscordManagedChannel, DiscordServerManagement
from discordbot.server_management import jobs
from discordbot.server_management.constants import DEFAULT_STAFF_ALLOW
from tests.data.discord_server_management import (
    DSM_ADOPT_ROLE_ID,
    DSM_BOT_ID,
    DSM_CATEGORY_ID,
    DSM_GUILD_ID,
    DSM_PLAYERS,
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

    def as_user(self, role: str) -> None:
        self.client.force_authenticate(
            CustomUser.objects.get(pk=self.data["users"][role])
        )

    def channels_url(self, kind: str = "tournament") -> str:
        pk = self.data["tournament_pk" if kind == "tournament" else "event_pk"]
        plural = "tournaments" if kind == "tournament" else "events"
        return f"/api/discord/{plural}/{pk}/discord-channels/"

    def start(self, method: str, url: str, body: dict[str, Any] | None = None) -> Any:
        response = getattr(self.client, method)(url, body or {}, format="json")
        self.assertEqual(response.status_code, 202, response.content)
        return self.drain(job_id=response.json()["job_id"])

    def writes(self) -> list[dict[str, Any]]:
        return self.client.get(BASE + "data/").json()["fake_writes"]

    def assert_roles_untouched(self) -> None:
        bad = [
            w
            for w in self.writes()
            if "/roles" in w["path"]
            and w["method"] in ("PUT", "PATCH", "DELETE", "POST")
        ]
        self.assertEqual(bad, [])

    def test_staff_runs_team_channel_lifecycle_through_worker_code(self) -> None:
        self.as_user("staff")
        url = self.channels_url()
        created = self.start("post", url, {"category_id": DSM_CATEGORY_ID})
        self.assertEqual(created["state"], "done", created)
        self.assertEqual(
            sorted(c["outcome"] for c in created["channels"]), ["created", "created"]
        )
        made = [
            w
            for w in self.writes()
            if w["method"] == "POST" and w["path"].endswith("/channels")
        ]
        self.assertEqual(
            sorted(w["json"]["name"] for w in made), ["DSM Team Alpha", "DSM Team Beta"]
        )
        self.assertTrue(all(w["json"]["user_limit"] == 5 for w in made))
        moved = self.start("post", url + "move/", {"direction": "to_teams"})
        outcomes = {m["user_pk"]: m["outcome"] for m in moved["moves"]}
        self.assertEqual(list(outcomes.values()).count("moved"), 9, moved)
        self.assertEqual(outcomes[DSM_PLAYERS[-1].pk], "not_in_voice")
        back = self.start("post", url + "move/", {"direction": "to_lobby"})
        self.assertEqual([m["outcome"] for m in back["moves"]].count("moved"), 9, back)
        removed = self.start("delete", url)
        self.assertEqual(removed["state"], "done", removed)
        self.assertEqual(
            [c["outcome"] for c in removed["channels"]], ["deleted", "deleted"]
        )
        deleted = [
            w["path"]
            for w in self.writes()
            if w["method"] in ("DELETE", "PATCH")
            and w["path"].startswith("/channels/")
            and "/permissions/" not in w["path"]
        ]
        self.assertEqual(len(deleted), 2)
        self.assertFalse(any(v in p for p in deleted for v in DSM_VOICE_IDS))
        self.assertFalse(
            DiscordManagedChannel.objects.filter(
                guild_id=DSM_GUILD_ID, state__in=("creating", "active")
            ).exists()
        )
        self.assert_roles_untouched()

    def test_occupied_channel_is_kept_with_bot_occupancy_counted(self) -> None:
        self.as_user("staff")
        url = self.channels_url()
        self.start("post", url, {"category_id": DSM_CATEGORY_ID})
        team_channel = DiscordManagedChannel.objects.filter(
            guild_id=DSM_GUILD_ID, kind="team_voice"
        ).first()
        assert team_channel is not None and team_channel.channel_id
        state = cache.get(f"dsm_fake_guild:{DSM_GUILD_ID}")
        state["voice_states"] = {DSM_BOT_ID: team_channel.channel_id}
        cache.set(f"dsm_fake_guild:{DSM_GUILD_ID}", state, None)
        removed = self.start("delete", url)
        self.assertEqual(
            {c["record_id"]: c["outcome"] for c in removed["channels"]}[
                team_channel.pk
            ],
            "occupied",
            removed,
        )
        self.assertEqual(removed["state"], "partial")
        team_channel.refresh_from_db()
        self.assertEqual(team_channel.state, "pending_delete")

    def test_private_child_is_outside_category_until_approved(self) -> None:
        self.client.post(
            BASE + "scenario/", {"scenario": "private_child"}, format="json"
        )
        self.as_user("staff")
        url = self.channels_url()
        self.start("post", url, {"category_id": DSM_CATEGORY_ID})
        moved = self.start("post", url + "move/", {"direction": "to_teams"})
        by_user = {m["user_pk"]: m["outcome"] for m in moved["moves"]}
        self.assertEqual(
            {by_user[u.pk] for u in DSM_PLAYERS[5:9]}, {"outside_category"}, moved
        )
        self.assertEqual({by_user[u.pk] for u in DSM_PLAYERS[:5]}, {"moved"})

    def test_create_optional_lobby(self) -> None:
        response = self.client.post(
            BASE + "scenario/", {"scenario": "no_lobby"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.as_user("staff")
        url = self.channels_url()
        rejected = self.client.post(
            url + "move/", {"direction": "to_lobby"}, format="json"
        )
        self.assertEqual(rejected.status_code, 409)
        self.assertEqual(rejected.json()["code"], "no_lobby")
        result = self.start(
            "post", url, {"category_id": DSM_CATEGORY_ID, "create_lobby": True}
        )
        self.assertEqual(len(result["channels"]), 3, result)
        self.assertEqual(result["state"], "done", result)
        self.assertIsNotNone(self.client.get(url).json()["lobby"])
        self.assert_roles_untouched()

    def test_unverified_player_is_reported_without_a_move(self) -> None:
        UserSocialAuth.objects.filter(user_id=DSM_PLAYERS[0].pk).delete()
        self.as_user("staff")
        url = self.channels_url()
        self.start("post", url, {"category_id": DSM_CATEGORY_ID})
        moved = self.start("post", url + "move/", {"direction": "to_teams"})
        self.assertEqual(
            {m["user_pk"]: m["outcome"] for m in moved["moves"]}[DSM_PLAYERS[0].pk],
            "no_discord",
        )
        self.assertFalse(
            any(
                w["method"] == "PATCH"
                and w["path"].endswith(f"/members/{DSM_PLAYERS[0].discord_id}")
                for w in self.writes()
            )
        )

    def test_explicitly_excluded_child_is_left_alone(self) -> None:
        row = DiscordServerManagement.objects.get(organization_id=self.data["org_pk"])
        row.categories.filter(channel_id=DSM_CATEGORY_ID).update(
            excluded_channel_ids=[DSM_VOICE_IDS[1]]
        )
        self.as_user("staff")
        url = self.channels_url()
        self.start("post", url, {"category_id": DSM_CATEGORY_ID})
        moved = self.start("post", url + "move/", {"direction": "to_teams"})
        by_user = {m["user_pk"]: m["outcome"] for m in moved["moves"]}
        self.assertEqual(
            {by_user[u.pk] for u in DSM_PLAYERS[5:9]}, {"outside_category"}
        )
        self.assert_roles_untouched()

    def test_job_plan_and_write_fence_respect_generation_changes(self) -> None:
        response = self.client.post(
            self.channels_url(), {"category_id": DSM_CATEGORY_ID}, format="json"
        )
        self.assertEqual(response.status_code, 202, response.content)
        job_id = response.json()["job_id"]
        client = InProcessClient()
        plan = client.fetch_channel_plan(
            "tournament", self.data["tournament_pk"], job_id=job_id
        )
        self.assertTrue(plan.available)
        row = DiscordServerManagement.objects.get(organization_id=self.data["org_pk"])
        row.sync_generation += 1
        row.save(update_fields=["sync_generation"])
        self.assertFalse(
            client.fetch_channel_plan(
                "tournament", self.data["tournament_pk"], job_id=job_id
            ).available
        )
        result = self.drain(job_id=job_id)
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["error"], "plan_unavailable")
        self.assertEqual(self.writes(), [])

    def test_event_scope_names_channels_after_event_teams(self) -> None:
        self.as_user("staff")
        created = self.start(
            "post", self.channels_url("event"), {"category_id": DSM_CATEGORY_ID}
        )
        self.assertEqual(
            sorted(c["name"] for c in created["channels"]),
            ["DSM Event Alpha", "DSM Event Beta"],
            created,
        )

    def test_member_league_staff_and_site_admin_cannot_write(self) -> None:
        for role in ("member", "league_staff", "site_admin"):
            self.as_user(role)
            for kind in ("tournament", "event"):
                response = self.client.post(
                    self.channels_url(kind),
                    {"category_id": DSM_CATEGORY_ID},
                    format="json",
                )
                self.assertEqual(response.status_code, 403, (role, kind))
                flags = self.client.get(
                    f"/api/tournaments/{self.data['tournament_pk']}/viewer/"
                ).json()
                self.assertFalse(flags["can_manage_discord_channels"], role)
        self.assertEqual(self.writes(), [])

    def test_run_pending_only_drains_fixture_jobs(self) -> None:
        other = jobs.create_job("remove", 999999, None, scope=("tournament", 1))
        self.assertEqual(
            self.client.post(
                BASE + "run-pending/", {"job_id": other}, format="json"
            ).status_code,
            404,
        )
        response = self.client.post(
            BASE + "run-pending/", {"job_id": other, "org_sync": True}, format="json"
        )
        self.assertEqual(response.status_code, 400)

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
