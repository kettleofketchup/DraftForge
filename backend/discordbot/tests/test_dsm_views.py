import json
import os
import subprocess
import sys
from pathlib import Path

from django.db.models import QuerySet
from django.test import SimpleTestCase
from django.utils import timezone

from discordbot.models import (
    DiscordManagedCategory,
    DiscordRoleRevocation,
    DiscordServerManagement,
)
from discordbot.permissions.flags import PermissionFlag as F
from discordbot.server_management.constants import (
    CATEGORY_CAP,
    DEFAULT_ADMIN_ALLOW,
)
from discordbot.server_management.discord_api import DiscordWriteError, Err, Ok
from discordbot.server_management.schemas import ServerManagementPatch, SetRoleRequest
from discordbot.tests.dsm_view_support import (
    ADMIN_ROLE,
    CATEGORY,
    NEW_ID,
    OTHER_CATEGORY,
    OTHER_GUILD,
    STAFF_ROLE,
    TEXT,
    VOICE,
    DsmViewTestCase,
    bits,
    scenario,
)
from org.models import Organization, OrgLog


class ConfigViewTests(DsmViewTestCase):
    def test_get_config_without_row_or_guild(self) -> None:
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=None)
        self.client.force_authenticate(self.owner)
        body = self.config(self.client.get(self.base))
        self.assertFalse(body["enabled"])
        self.assertEqual(body["state"], "disabled")
        self.assertTrue(body["viewer"]["can_manage"])
        for item in body["setup"].values():
            self.assertEqual(item["status"], "missing", body["setup"])
        self.assertFalse(DiscordServerManagement.objects.exists())
        response = self.client.patch(self.base, {"enabled": True}, format="json")
        self.error(response, 409, "unverified_guild")

    def test_enable_requires_setup(self) -> None:
        self.verified()
        response = self.client.patch(self.base, {"enabled": True}, format="json")
        body = self.error(response, 409, "setup_incomplete")
        self.assertEqual(body["missing"], ["admin_role", "staff_role", "category"])
        row = self.ready_row_after_setup()
        body = self.config(
            self.client.patch(self.base, {"enabled": True}, format="json")
        )
        self.assertTrue(body["enabled"])
        row.refresh_from_db()
        self.assertEqual(row.state, "enabled")

    def ready_row_after_setup(self) -> DiscordServerManagement:
        row = DiscordServerManagement.objects.get(organization=self.org)
        DiscordServerManagement.objects.filter(pk=row.pk).update(
            admin_role_id=ADMIN_ROLE, staff_role_id=STAFF_ROLE
        )
        DiscordManagedCategory.objects.create(
            management=row,
            guild_id=row.guild_id,
            channel_id=CATEGORY,
            origin="adopted",
        )
        return row

    def test_get_config_ready_setup_ok(self) -> None:
        self.ready()
        body = self.config(self.client.get(self.base))
        self.assertTrue(body["verified"])
        self.assertFalse(body["stale"])
        for key, item in body["setup"].items():
            self.assertEqual(item["status"], "ok", key)
        self.assertEqual(body["categories"][0]["channel_id"], CATEGORY)
        self.assertEqual(body["role_members_preview"]["unlinked"], 2)

    def test_server_bits_missing_reported(self) -> None:
        self.ready()
        self.arm(scenario(bot_grants=bits(F.VIEW_CHANNEL)))
        body = self.config(self.client.get(self.base))
        item = body["setup"]["server_bits"]
        self.assertEqual(item["status"], "missing")
        self.assertIn("MANAGE_ROLES", item["reason"])

    def test_rw_matrix(self) -> None:
        self.ready()
        self.patch_api("edit_role", Ok({}))
        cases = [
            (self.staff, 200, 403, False),
            (self.outsider, 403, 403, False),
            (self.site_admin, 200, 403, False),
            (self.admin, 200, 200, True),
            (self.owner, 200, 200, True),
        ]
        for user, read, write, can_manage in cases:
            with self.subTest(user=user.username):
                self.client.force_authenticate(user)
                response = self.client.get(self.base)
                self.assertEqual(response.status_code, read)
                if read == 200:
                    self.assertIs(response.json()["viewer"]["can_manage"], can_manage)
                else:
                    self.error(response, 403, "not_permitted")
                response = self.client.patch(
                    self.base, {"staff_role_name": "Crew"}, format="json"
                )
                self.assertEqual(response.status_code, write, response.content)
                for path, payload in (
                    ("sync/", {}),
                    ("reset/", {}),
                    ("roles/", {"which": "admin", "mode": "create"}),
                    ("categories/", {"mode": "create", "name": "X"}),
                ):
                    if write == 403:
                        self.error(
                            self.client.post(self.base + path, payload, format="json"),
                            403,
                            "not_permitted",
                        )

    def test_patch_dirty_only_and_bumps_generation(self) -> None:
        row = self.ready()
        self.patch_api("edit_role", Ok({"id": STAFF_ROLE}))
        before = row.sync_generation
        self.config(
            self.client.patch(
                self.base,
                {"admin_role_name": "DF Admin", "staff_role_name": "Crew"},
                format="json",
            )
        )
        row.refresh_from_db()
        self.assertEqual(row.staff_role_name, "Crew")
        self.assertGreater(row.sync_generation, before)
        log = OrgLog.objects.nocache().get(action="discord_management_update")
        self.assertEqual(log.details["changed"], ["staff_role_name"])
        self.enqueue.assert_called_once_with([self.org.pk], "config_updated")
        self.enqueue.reset_mock()
        generation = row.sync_generation
        self.config(
            self.client.patch(self.base, {"staff_role_name": "Crew"}, format="json")
        )
        row.refresh_from_db()
        self.assertEqual(row.sync_generation, generation)
        self.enqueue.assert_not_called()

    def test_patch_permissions_flag_names(self) -> None:
        row = self.ready()
        body = self.config(
            self.client.patch(
                self.base,
                {"staff_permissions": ["VIEW_CHANNEL", "CONNECT"]},
                format="json",
            )
        )
        self.assertEqual(body["staff_role"]["permissions"], ["VIEW_CHANNEL", "CONNECT"])
        row.refresh_from_db()
        self.assertEqual(row.staff_allow(), bits(F.VIEW_CHANNEL, F.CONNECT))

    def test_patch_bits_outside_mask_400(self) -> None:
        self.ready()
        for flags in (["ADMINISTRATOR"], ["STREAM"], ["NOT_A_FLAG"]):
            with self.subTest(flags=flags):
                response = self.client.patch(
                    self.base, {"admin_permissions": flags}, format="json"
                )
                self.assertEqual(response.status_code, 400, response.content)
                self.assertIn(
                    response.json()["code"], ("invalid_permissions", "invalid_request")
                )
        row = DiscordServerManagement.objects.get(organization=self.org)
        self.assertEqual(row.admin_allow(), DEFAULT_ADMIN_ALLOW)
        self.error(
            self.client.patch(
                self.base, {"admin_permissions": ["STREAM"]}, format="json"
            ),
            400,
            "invalid_permissions",
        )

    def test_role_name_patch_calls_edit_role_once(self) -> None:
        self.ready()
        edit = self.patch_api("edit_role", Ok({"id": ADMIN_ROLE}))
        self.config(
            self.client.patch(
                self.base, {"admin_role_name": "Org Admin"}, format="json"
            )
        )
        edit.assert_called_once()
        self.assertEqual(edit.call_args.args[:2], ("920000000000000001", ADMIN_ROLE))
        self.assertEqual(edit.call_args.kwargs["name"], "Org Admin")

    def test_non_name_patch_never_renames(self) -> None:
        self.ready()
        edit = self.patch_api("edit_role", Ok({}))
        self.config(
            self.client.patch(
                self.base, {"staff_permissions": ["VIEW_CHANNEL"]}, format="json"
            )
        )
        edit.assert_not_called()

    def test_role_name_rename_failure_409_name_not_saved(self) -> None:
        row = self.ready()
        self.patch_api(
            "edit_role", Err(DiscordWriteError.missing_permissions, 403, 50013)
        )
        body = self.error(
            self.client.patch(self.base, {"admin_role_name": "Nope"}, format="json"),
            409,
            "discord_error",
        )
        self.assertEqual(body["discord_code"], 50013)
        row.refresh_from_db()
        self.assertEqual(row.admin_role_name, "DF Admin")

    def test_rename_role_above_bot_409(self) -> None:
        self.ready(admin_role_id="920000000000000014")
        self.patch_api(
            "edit_role", Err(DiscordWriteError.missing_permissions, 403, 50013)
        )
        self.error(
            self.client.patch(self.base, {"admin_role_name": "Nope"}, format="json"),
            409,
            "role_above_bot",
        )

    def test_roles_and_categories_while_disabled(self) -> None:
        self.verified()
        self.patch_api("create_role", Ok({"id": NEW_ID}))
        self.patch_api("create_category", Ok({"id": "920000000000000098"}))
        body = self.config(
            self.client.post(
                self.base + "roles/",
                {"which": "admin", "mode": "create"},
                format="json",
            ),
            201,
        )
        self.assertEqual(body["admin_role"]["id"], NEW_ID)
        self.assertEqual(body["admin_role"]["origin"], "created")
        body = self.config(
            self.client.post(
                self.base + "categories/",
                {"mode": "create", "name": "Tournament Category"},
                format="json",
            ),
            201,
        )
        self.assertEqual(body["state"], "disabled")
        self.assertEqual(body["categories"][0]["origin"], "created")

    def test_disable_moves_to_revoking(self) -> None:
        row = self.ready(state="enabled")
        body = self.config(
            self.client.patch(self.base, {"enabled": False}, format="json")
        )
        self.assertEqual(body["state"], "revoking")
        self.assertFalse(body["enabled"])
        row.refresh_from_db()
        self.assertEqual(row.state, "revoking")
        self.assertTrue(
            OrgLog.objects.nocache()
            .filter(action="discord_management_disable")
            .exists()
        )

    def test_duplicate_disable_has_no_second_effect(self) -> None:
        self.ready(state="enabled")
        self.config(self.client.patch(self.base, {"enabled": False}, format="json"))
        self.config(self.client.patch(self.base, {"enabled": False}, format="json"))
        self.assertEqual(
            OrgLog.objects.nocache()
            .filter(action="discord_management_disable")
            .count(),
            1,
        )
        self.assertEqual(self.enqueue.call_count, 1)

    def test_missing_org_and_category_use_typed_404(self) -> None:
        self.error(
            self.client.get("/api/discord/organizations/999999/server-management/"),
            404,
            "not_found",
        )
        self.ready()
        self.error(
            self.client.delete(self.base + "categories/999999/"), 404, "not_found"
        )

    def test_reenable_while_revoking(self) -> None:
        row = self.ready(state="revoking")
        self.config(self.client.patch(self.base, {"enabled": True}, format="json"))
        row.refresh_from_db()
        self.assertEqual(row.state, "enabled")
        self.assertTrue(
            OrgLog.objects.nocache().filter(action="discord_management_enable").exists()
        )

    def test_create_role_guild_role_limit_409(self) -> None:
        self.verified()
        self.patch_api(
            "create_role", Err(DiscordWriteError.guild_role_limit, 400, 30005)
        )
        self.error(
            self.client.post(
                self.base + "roles/",
                {"which": "staff", "mode": "create"},
                format="json",
            ),
            409,
            "guild_role_limit",
        )
        self.assertIsNone(
            DiscordServerManagement.objects.get(organization=self.org).staff_role_id
        )

    def test_replace_role_writes_revocation_and_orglog(self) -> None:
        self.ready()
        self.patch_api("create_role", Ok({"id": NEW_ID}))
        self.config(
            self.client.post(
                self.base + "roles/",
                {"which": "admin", "mode": "create"},
                format="json",
            ),
            201,
        )
        revocation = DiscordRoleRevocation.objects.get()
        self.assertEqual(revocation.role_id, ADMIN_ROLE)
        self.assertEqual(revocation.reason, "role_replaced")
        self.assertTrue(revocation.delete_role)
        self.assertEqual(revocation.category_ids, [CATEGORY])
        self.assertTrue(
            OrgLog.objects.nocache().filter(action="discord_role_replace").exists()
        )
        self.enqueue_revocations.assert_called_once_with([revocation.pk])

    def test_category_create_enqueues_apply(self) -> None:
        self.ready(state="enabled")
        create = self.patch_api("create_category", Ok({"id": NEW_ID}))
        self.config(
            self.client.post(
                self.base + "categories/",
                {"mode": "create", "name": "More Voice"},
                format="json",
            ),
            201,
        )
        create.assert_called_once()
        category = DiscordManagedCategory.objects.get(channel_id=NEW_ID)
        self.assertEqual(category.origin, "created")
        self.enqueue.assert_called_once_with([self.org.pk], "category_added")
        self.assertTrue(
            OrgLog.objects.nocache().filter(action="discord_category_add").exists()
        )

    def test_category_cap_counts_active_and_removing(self) -> None:
        row = self.ready()
        for i in range(CATEGORY_CAP - 2):
            DiscordManagedCategory.objects.create(
                management=row,
                guild_id=row.guild_id,
                channel_id=str(930000000000000000 + i),
                origin="created",
                state="removing" if i == 0 else "active",
            )
        DiscordManagedCategory.objects.create(
            management=row,
            guild_id=row.guild_id,
            channel_id="930000000000000100",
            origin="created",
            state="missing",
        )
        create = self.patch_api("create_category", Ok({"id": NEW_ID}))
        payload = {"mode": "create", "name": "Extra"}
        self.config(
            self.client.post(self.base + "categories/", payload, format="json"), 201
        )
        self.error(
            self.client.post(self.base + "categories/", payload, format="json"),
            409,
            "category_limit",
        )
        self.assertEqual(create.call_count, 1)

    def test_category_delete_sets_removing(self) -> None:
        row = self.ready()
        category = row.categories.get()
        self.config(self.client.delete(f"{self.base}categories/{category.pk}/"))
        category.refresh_from_db()
        self.assertEqual(category.state, "removing")
        self.assertTrue(
            OrgLog.objects.nocache().filter(action="discord_category_remove").exists()
        )

    def test_missing_category_deleted_immediately(self) -> None:
        row = self.ready()
        category = row.categories.get()
        DiscordManagedCategory.objects.filter(pk=category.pk).update(state="missing")
        self.config(self.client.delete(f"{self.base}categories/{category.pk}/"))
        self.assertFalse(DiscordManagedCategory.objects.filter(pk=category.pk).exists())

    def test_created_category_channel_delete_only_when_empty(self) -> None:
        row = self.ready()
        category = row.categories.get()
        DiscordManagedCategory.objects.filter(pk=category.pk).update(origin="created")
        delete = self.patch_api("delete_channel", Ok(None))
        url = f"{self.base}categories/{category.pk}/?delete_channel=true"
        self.error(self.client.delete(url), 409, "category_not_empty")
        delete.assert_not_called()
        empty = scenario()
        empty[f"/guilds/{self.org.discord_server_id}/channels"] = [
            c
            for c in empty[f"/guilds/{self.org.discord_server_id}/channels"]
            if c.get("parent_id") != CATEGORY
        ]
        self.arm(empty)
        self.config(self.client.delete(url))
        delete.assert_called_once()
        self.assertFalse(DiscordManagedCategory.objects.filter(pk=category.pk).exists())

    def test_lobby_must_be_voice_child_of_category(self) -> None:
        row = self.ready()
        category = row.categories.get()
        url = f"{self.base}categories/{category.pk}/"
        for bad in (TEXT, OTHER_CATEGORY, "920000000000000077"):
            with self.subTest(lobby=bad):
                self.error(
                    self.client.patch(url, {"lobby_channel_id": bad}, format="json"),
                    400,
                    "unknown_id",
                )
        body = self.config(
            self.client.patch(url, {"lobby_channel_id": VOICE}, format="json")
        )
        self.assertEqual(body["categories"][0]["lobby_channel_id"], VOICE)
        body = self.config(
            self.client.patch(url, {"lobby_channel_id": None}, format="json")
        )
        self.assertIsNone(body["categories"][0]["lobby_channel_id"])

    def test_sync_now_throttled_per_org(self) -> None:
        self.ready(state="enabled")
        response = self.client.post(self.base + "sync/")
        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(response.json(), {"sync_state": "queued"})
        self.client.force_authenticate(self.owner)
        response = self.client.post(self.base + "sync/")
        body = self.error(response, 429, "rate_limited")
        self.assertIn("Retry-After", response)
        self.assertGreater(body["retry_after"], 0)
        other = Organization.objects.create(
            name="Other Views Org", owner=self.outsider, discord_server_id=OTHER_GUILD
        )
        DiscordServerManagement.objects.create(
            organization=other,
            guild_id=OTHER_GUILD,
            verified_at=timezone.now(),
            state="enabled",
        )
        self.client.force_authenticate(self.outsider)
        response = self.client.post(
            f"/api/discord/organizations/{other.pk}/server-management/sync/"
        )
        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(self.enqueue_sync.call_count, 2)

    def test_sync_now_disabled_409(self) -> None:
        self.ready()
        self.error(self.client.post(self.base + "sync/"), 409, "management_disabled")

    def test_reset_runs_switch_with_reset_reason(self) -> None:
        row = self.ready(state="enabled")
        body = self.config(self.client.post(self.base + "reset/"))
        self.assertEqual(body["state"], "disabled")
        self.assertFalse(body["verified"])
        row.refresh_from_db()
        self.assertIsNone(row.guild_id)
        self.assertIsNone(row.admin_role_id)
        self.assertFalse(row.categories.exists())
        revocations = DiscordRoleRevocation.objects.filter(reason="reset")
        self.assertEqual(revocations.count(), 2)
        self.assertTrue(
            OrgLog.objects.nocache().filter(action="discord_management_reset").exists()
        )
        self.enqueue_revocations.assert_called_once_with(
            sorted(revocations.values_list("pk", flat=True))
        )

    def test_stale_config_409_on_every_write(self) -> None:
        row = self.ready()
        category = row.categories.get()
        QuerySet.update(
            Organization.objects.filter(pk=self.org.pk), discord_server_id=OTHER_GUILD
        )
        body = self.config(self.client.get(self.base))
        self.assertTrue(body["stale"])
        self.assertEqual(body["setup"]["verified_guild"]["reason"], "stale_config")
        writes = [
            ("patch", "", {"staff_role_name": "X"}),
            ("post", "roles/", {"which": "admin", "mode": "create"}),
            ("post", "categories/", {"mode": "create", "name": "X"}),
            ("patch", f"categories/{category.pk}/", {"lobby_channel_id": None}),
            ("delete", f"categories/{category.pk}/", None),
            ("post", f"categories/{category.pk}/include/", {"channel_id": VOICE}),
            ("post", "sync/", {}),
        ]
        for method, path, payload in writes:
            with self.subTest(path=path, method=method):
                response = getattr(self.client, method)(
                    self.base + path, payload, format="json"
                )
                self.error(response, 409, "stale_config")
        self.config(self.client.post(self.base + "reset/"))

    def test_server_id_patch_unbinds_then_writes_409_unverified_guild(self) -> None:
        self.ready()
        self.client.force_authenticate(self.owner)
        response = self.client.patch(
            f"/api/organizations/{self.org.pk}/",
            {"discord_server_id": OTHER_GUILD},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.error(
            self.client.patch(self.base, {"staff_role_name": "X"}, format="json"),
            409,
            "unverified_guild",
        )

    def test_unverified_guild_409(self) -> None:
        self.verified(verified_at=None)
        self.error(
            self.client.post(
                self.base + "roles/",
                {"which": "admin", "mode": "create"},
                format="json",
            ),
            409,
            "unverified_guild",
        )

    def test_invalid_body_400(self) -> None:
        self.ready()
        self.error(
            self.client.patch(self.base, {"bogus": 1}, format="json"),
            400,
            "invalid_request",
        )
        self.error(
            self.client.post(
                self.base + "roles/", {"which": "admin", "mode": "adopt"}, format="json"
            ),
            400,
            "invalid_request",
        )

    def test_orglog_rows_written(self) -> None:
        self.ready()
        self.patch_api("edit_role", Ok({}))
        self.client.patch(
            self.base,
            {"admin_role_name": "Org Admin", "enabled": True},
            format="json",
        )
        actions = set(
            OrgLog.objects.nocache()
            .filter(organization=self.org)
            .values_list("action", flat=True)
        )
        self.assertTrue(
            {"discord_management_update", "discord_management_enable"} <= actions
        )
        log = OrgLog.objects.nocache().get(action="discord_management_update")
        self.assertEqual(log.actor, self.admin)


class OrgDetailStateTests(DsmViewTestCase):
    def test_org_detail_management_state_fresh_after_enable(self) -> None:
        row = self.ready()
        url = f"/api/organizations/{self.org.pk}/"
        self.assertEqual(
            self.client.get(url).json()["discord_management_state"], "disabled"
        )
        self.config(self.client.patch(self.base, {"enabled": True}, format="json"))
        self.assertEqual(
            self.client.get(url).json()["discord_management_state"], "enabled"
        )
        self.client.force_authenticate(self.outsider)
        self.assertEqual(
            self.client.get(url).json()["discord_management_state"], "enabled"
        )
        row.delete()
        self.assertEqual(
            self.client.get(url).json()["discord_management_state"], "disabled"
        )


class ExporterTest(SimpleTestCase):
    def test_export_schema_runs_isolated(self) -> None:
        script = (
            Path(__file__).resolve().parents[1]
            / "server_management"
            / "export_schema.py"
        )
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("DJANGO_")
        }
        result = subprocess.run(
            [sys.executable, "-I", str(script)],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        bundle = json.loads(result.stdout)
        self.assertEqual(bundle["schema"]["title"], "DiscordTeamChannelsApi")
        self.assertTrue(
            {
                "ServerManagementConfig",
                "ServerManagementPatch",
                "SetRoleRequest",
                "AddCategoryRequest",
                "ServerManagementError",
                "ConfirmRequired",
                "TeamChannelsResponse",
                "CreateTeamChannelsRequest",
                "MoveRequest",
                "JobStatus",
            }
            <= bundle["schema"]["$defs"].keys()
        )

    def test_exported_request_schemas_allow_minimal_payloads(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                str(
                    Path(__file__).resolve().parents[1]
                    / "server_management/export_schema.py"
                ),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        defs = json.loads(result.stdout)["schema"]["$defs"]
        self.assertEqual(defs["SetRoleRequest"]["required"], ["which", "mode"])
        self.assertNotIn("required", defs["ServerManagementPatch"])
        self.assertNotIn("default", defs["SetRoleRequest"]["properties"]["confirm"])
        SetRoleRequest.model_validate({"which": "staff", "mode": "create"})
        ServerManagementPatch.model_validate({"enabled": True})
