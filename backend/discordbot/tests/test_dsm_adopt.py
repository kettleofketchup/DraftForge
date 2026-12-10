from typing import Any

from django.core.cache import cache
from django.utils import timezone
from social_django.models import UserSocialAuth

from app.models import CustomUser
from discordbot.models import (
    DiscordManagedCategory,
    DiscordRoleRevocation,
    DiscordServerManagement,
)
from discordbot.permissions.flags import BIT
from discordbot.permissions.flags import PermissionFlag as F
from discordbot.server_management.constants import (
    MANAGEABLE_OVERWRITE_MASK,
    org_lease_key,
)
from discordbot.server_management.discord_api import DiscordWriteError, Err, Ok
from discordbot.tests.dsm_view_support import (
    ACTOR,
    ACTOR_GRANTS,
    ACTOR_ROLE,
    ADMIN_ROLE,
    ADOPT_ROLE,
    BOT,
    CATEGORY,
    HIGH_ROLE,
    MANAGED_ROLE,
    OTHER_CATEGORY,
    OWNER,
    PRIVATE,
    STAFF_ROLE,
    TEXT,
    VOICE,
    DsmViewTestCase,
    G,
    actor_member,
    bits,
    channel,
    overwrite,
    role,
    scenario,
)
from org.models import Organization, OrgLog

LOW_ROLE = "920000000000000030"
PERM_ROLE = "920000000000000031"
WEAK_ROLE = "920000000000000032"
ADMINISTRATOR_ROLE = "920000000000000033"
SPARE_ROLE = "920000000000000034"


def extra_roles() -> list[dict[str, Any]]:
    return [
        role(PERM_ROLE, "Has Perms", 2, bits(F.KICK_MEMBERS, F.MANAGE_ROLES)),
        role(WEAK_ROLE, "Weak", 5, bits(F.VIEW_CHANNEL)),
        role(ADMINISTRATOR_ROLE, "Admins", 6, bits(F.ADMINISTRATOR)),
        role(SPARE_ROLE, "Spare", 4),
    ]


class RoleAdoptTests(DsmViewTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.arm(scenario(roles=extra_roles()))
        self.row = self.ready()
        self.url = self.base + "roles/"

    def adopt(self, role_id: str, which: str = "staff", **extra: Any) -> Any:
        return self.client.post(
            self.url,
            {"which": which, "mode": "adopt", "role_id": role_id, **extra},
            format="json",
        )

    def test_adopt_managed_role_409(self) -> None:
        self.error(self.adopt(MANAGED_ROLE, confirm=True), 409, "role_managed")

    def test_adopt_above_bot_409(self) -> None:
        self.error(self.adopt(HIGH_ROLE, confirm=True), 409, "role_above_bot")

    def test_unknown_and_everyone_role_400(self) -> None:
        self.error(self.adopt("920000000000000088", confirm=True), 400, "unknown_id")
        self.error(self.adopt(G, confirm=True), 400, "unknown_id")

    def test_adopt_nonzero_perms_409_then_clear_permissions_path(self) -> None:
        body = self.error(
            self.adopt(PERM_ROLE, confirm=True), 409, "role_has_permissions"
        )
        self.assertEqual(set(body["missing"]), {"KICK_MEMBERS", "MANAGE_ROLES"})
        edit = self.patch_api("edit_role", Ok({"id": PERM_ROLE}))
        body = self.error(
            self.adopt(PERM_ROLE, clear_permissions=True), 409, "confirm_required"
        )
        self.assertEqual(
            set(body["confirm"]["bits_to_clear"]), {"KICK_MEMBERS", "MANAGE_ROLES"}
        )
        edit.assert_not_called()
        self.config(self.adopt(PERM_ROLE, clear_permissions=True, confirm=True), 201)
        edit.assert_called_once()
        self.assertEqual(edit.call_args.kwargs["permissions"], "0")

    def test_clear_permissions_50013_maps_discord_error(self) -> None:
        self.patch_api(
            "edit_role", Err(DiscordWriteError.missing_permissions, 403, 50013)
        )
        body = self.error(
            self.adopt(PERM_ROLE, clear_permissions=True, confirm=True),
            409,
            "discord_error",
        )
        self.assertIn("Clear permissions", body["detail"])
        self.row.refresh_from_db()
        self.assertEqual(self.row.staff_role_id, STAFF_ROLE)

    def test_adopt_role_has_overwrites_409_with_channel_names(self) -> None:
        channels = scenario()[f"/guilds/{G}/channels"]
        channels.append(
            channel(
                "920000000000000040",
                "Elsewhere",
                2,
                None,
                [overwrite(ADOPT_ROLE, allow=BIT[F.CONNECT])],
            )
        )
        self.arm(scenario(roles=extra_roles(), channels=channels))
        body = self.error(
            self.adopt(ADOPT_ROLE, confirm=True), 409, "role_has_overwrites"
        )
        self.assertEqual(body["channels"], ["Elsewhere"])

    def test_adopt_role_has_denies_409(self) -> None:
        channels = scenario()[f"/guilds/{G}/channels"]
        for entry in channels:
            if entry["id"] == VOICE:
                entry["permission_overwrites"] = [
                    overwrite(ADOPT_ROLE, deny=BIT[F.SPEAK])
                ]
        self.arm(scenario(roles=extra_roles(), channels=channels))
        body = self.error(self.adopt(ADOPT_ROLE, confirm=True), 409, "role_has_denies")
        self.assertEqual(body["channels"], ["Team 1 Voice"])

    def test_confirm_required_flow_member_count(self) -> None:
        self.list_members.return_value = Ok(
            [
                {"user": {"id": "920000000000000050"}, "roles": [ADOPT_ROLE]},
                {"user": {"id": "920000000000000051"}, "roles": [ADOPT_ROLE]},
                {"user": {"id": "920000000000000052"}, "roles": []},
            ]
        )
        body = self.error(self.adopt(ADOPT_ROLE), 409, "confirm_required")
        self.assertEqual(body["confirm"]["existing_member_count"], 2)
        self.row.refresh_from_db()
        self.assertEqual(self.row.staff_role_id, STAFF_ROLE)
        body = self.config(self.adopt(ADOPT_ROLE, confirm=True), 201)
        self.assertEqual(body["staff_role"]["id"], ADOPT_ROLE)
        self.assertEqual(body["staff_role"]["origin"], "adopted")

    def test_adoption_uses_live_roles_not_cached_preview(self) -> None:
        self.error(self.adopt(ADOPT_ROLE), 409, "confirm_required")
        data = scenario(roles=extra_roles())
        for entry in data[f"/guilds/{G}"]["roles"]:
            if entry["id"] == ADOPT_ROLE:
                entry["permissions"] = str(BIT[F.KICK_MEMBERS])
        cache.set(f"discord_perm_fixture:{G}", data)
        self.error(self.adopt(ADOPT_ROLE, confirm=True), 409, "role_has_permissions")
        self.row.refresh_from_db()
        self.assertEqual(self.row.staff_role_id, STAFF_ROLE)

    def test_adoption_waits_for_other_org_binding_same_role(self) -> None:
        cache.set(f"dsm_role_binding:{ADOPT_ROLE}", "other-org", 60)
        self.error(self.adopt(ADOPT_ROLE, confirm=True), 409, "role_in_use")
        self.row.refresh_from_db()
        self.assertEqual(self.row.staff_role_id, STAFF_ROLE)
        self.assertFalse(DiscordRoleRevocation.objects.exists())

    def test_writes_wait_for_org_lease_before_discord_side_effects(self) -> None:
        create = self.patch_api("create_role", Ok({"id": SPARE_ROLE}))
        edit = self.patch_api("edit_role", Ok({}))
        cache.set(org_lease_key(self.org.pk), "reset-or-sync", 60)
        self.error(
            self.client.post(
                self.url, {"which": "staff", "mode": "create"}, format="json"
            ),
            409,
            "sync_in_progress",
        )
        self.error(
            self.client.patch(self.base, {"staff_role_name": "Renamed"}, format="json"),
            409,
            "sync_in_progress",
        )
        self.error(
            self.adopt(PERM_ROLE, confirm=True, clear_permissions=True),
            409,
            "sync_in_progress",
        )
        create.assert_not_called()
        edit.assert_not_called()

    def test_revalidation_prevents_stale_discord_writes_after_reset(self) -> None:
        create = self.patch_api("create_role", Ok({"id": SPARE_ROLE}))
        edit = self.patch_api("edit_role", Ok({}))
        self.patch(
            "discordbot.server_management.views.common._management",
            return_value=self.row,
        )
        DiscordServerManagement.objects.filter(pk=self.row.pk).update(
            guild_id=None, verified_at=None
        )
        self.error(
            self.client.post(
                self.url, {"which": "staff", "mode": "create"}, format="json"
            ),
            409,
            "unverified_guild",
        )
        self.error(
            self.client.patch(self.base, {"staff_role_name": "Renamed"}, format="json"),
            409,
            "unverified_guild",
        )
        self.error(
            self.adopt(PERM_ROLE, confirm=True, clear_permissions=True),
            409,
            "unverified_guild",
        )
        create.assert_not_called()
        edit.assert_not_called()

    def test_role_binding_in_another_guild_cannot_be_adopted(self) -> None:
        other = Organization.objects.create(name="Different Guild Binding")
        DiscordServerManagement.objects.create(
            organization=other,
            guild_id="920000000000000090",
            admin_role_id=ADOPT_ROLE,
        )
        self.error(self.adopt(ADOPT_ROLE, confirm=True), 409, "role_in_use")

    def test_role_already_set(self) -> None:
        self.error(self.adopt(STAFF_ROLE, confirm=True), 409, "role_already_set")

    def test_role_in_use_other_slot_and_other_org(self) -> None:
        self.error(self.adopt(ADMIN_ROLE, confirm=True), 409, "role_in_use")
        other = Organization.objects.create(name="Other Adopt Org", owner=self.outsider)
        DiscordServerManagement.objects.create(
            organization=other,
            guild_id=G,
            verified_at=timezone.now(),
            admin_role_id=ADOPT_ROLE,
        )
        self.error(self.adopt(ADOPT_ROLE, confirm=True), 409, "role_in_use")

    def test_role_being_revoked_and_own_org_cancel(self) -> None:
        foreign = DiscordRoleRevocation.objects.create(
            org_id=None,
            guild_id=G,
            role_id=ADOPT_ROLE,
            origin="adopted",
            reason="org_deleted",
        )
        self.error(self.adopt(ADOPT_ROLE, confirm=True), 409, "role_being_revoked")
        foreign.delete()
        own = DiscordRoleRevocation.objects.create(
            org_id=self.org.pk,
            guild_id=G,
            role_id=ADOPT_ROLE,
            origin="adopted",
            reason="role_replaced",
        )
        cache.set(org_lease_key(self.org.pk), "running", 60)
        self.error(self.adopt(ADOPT_ROLE, confirm=True), 409, "sync_in_progress")
        self.assertTrue(DiscordRoleRevocation.objects.filter(pk=own.pk).exists())
        cache.delete(org_lease_key(self.org.pk))
        self.config(self.adopt(ADOPT_ROLE, confirm=True), 201)
        self.assertFalse(DiscordRoleRevocation.objects.filter(pk=own.pk).exists())

    def test_own_revocation_does_not_hide_foreign_revocation(self) -> None:
        own = DiscordRoleRevocation.objects.create(
            org_id=self.org.pk,
            guild_id=G,
            role_id=ADOPT_ROLE,
            origin="adopted",
            reason="role_replaced",
        )
        foreign = DiscordRoleRevocation.objects.create(
            org_id=None,
            guild_id=G,
            role_id=ADOPT_ROLE,
            origin="adopted",
            reason="org_deleted",
        )
        self.error(self.adopt(ADOPT_ROLE, confirm=True), 409, "role_being_revoked")
        self.assertTrue(DiscordRoleRevocation.objects.filter(pk=own.pk).exists())
        self.assertTrue(DiscordRoleRevocation.objects.filter(pk=foreign.pk).exists())
        self.row.refresh_from_db()
        self.assertEqual(self.row.staff_role_id, STAFF_ROLE)

    def test_adopt_revokes_replaced_role_once(self) -> None:
        self.config(self.adopt(ADOPT_ROLE, confirm=True), 201)
        revocation = DiscordRoleRevocation.objects.get(role_id=STAFF_ROLE)
        self.enqueue_revocations.assert_called_once_with([revocation.pk])

    def test_adopt_copies_discord_name(self) -> None:
        body = self.config(self.adopt(ADOPT_ROLE, confirm=True), 201)
        self.assertEqual(body["staff_role"]["name"], "Casters")
        self.assertTrue(
            OrgLog.objects.nocache().filter(action="discord_role_adopt").exists()
        )
        revocation = DiscordRoleRevocation.objects.get(role_id=STAFF_ROLE)
        self.assertEqual(revocation.reason, "role_replaced")

    def test_actor_unlinked_409(self) -> None:
        self.client.force_authenticate(self.owner)
        self.error(
            self.adopt(ADOPT_ROLE, confirm=True), 409, "discord_account_unlinked"
        )

    def test_spoofed_discord_id_without_oauth_proof_409(self) -> None:
        CustomUser.objects.filter(pk=self.admin.pk).update(discordId=OWNER)
        UserSocialAuth.objects.filter(user=self.admin).delete()
        self.client.force_authenticate(
            CustomUser.objects.nocache().get(pk=self.admin.pk)
        )
        self.get_member.return_value = Ok({"user": {"id": OWNER}, "roles": []})
        self.error(
            self.adopt(ADOPT_ROLE, confirm=True), 409, "discord_account_unverified"
        )
        self.get_member.assert_not_called()
        UserSocialAuth.objects.create(user=self.admin, provider="discord", uid=ACTOR)
        self.error(
            self.adopt(ADOPT_ROLE, confirm=True), 409, "discord_account_unverified"
        )
        CustomUser.objects.filter(pk=self.admin.pk).update(discordId=ACTOR)
        self.client.force_authenticate(
            CustomUser.objects.nocache().get(pk=self.admin.pk)
        )
        self.get_member.return_value = Ok(actor_member())
        self.config(self.adopt(ADOPT_ROLE, confirm=True), 201)

    def test_adopt_role_held_by_bot_409(self) -> None:
        data = scenario(roles=extra_roles())
        data[f"/guilds/{G}/members/{BOT}"]["roles"].append(ADOPT_ROLE)
        self.arm(data)
        self.error(self.adopt(ADOPT_ROLE, confirm=True), 409, "role_held_by_bot")

    def test_actor_without_manage_roles_403(self) -> None:
        self.get_member.return_value = Ok(actor_member(WEAK_ROLE))
        self.error(
            self.adopt(ADOPT_ROLE, confirm=True), 403, "discord_authority_required"
        )
        self.get_member.return_value = Err(DiscordWriteError.not_in_guild, 404, 10007)
        self.error(
            self.adopt(ADOPT_ROLE, confirm=True), 403, "discord_authority_required"
        )

    def test_actor_role_below_adopted_403(self) -> None:
        self.arm(
            scenario(
                roles=[
                    *extra_roles(),
                    role(LOW_ROLE, "Low Helpers", 1, bits(*ACTOR_GRANTS)),
                ]
            )
        )
        self.get_member.return_value = Ok(actor_member(LOW_ROLE))
        self.error(
            self.adopt(ADOPT_ROLE, confirm=True), 403, "discord_authority_required"
        )

    def test_administrator_below_adopted_role_403(self) -> None:
        self.arm(
            scenario(
                roles=[
                    *extra_roles(),
                    role(LOW_ROLE, "Low Admins", 1, bits(F.ADMINISTRATOR)),
                ]
            )
        )
        self.get_member.return_value = Ok(actor_member(LOW_ROLE))
        self.error(
            self.adopt(ADOPT_ROLE, confirm=True), 403, "discord_authority_required"
        )

    def test_timed_out_actor_403(self) -> None:
        member = actor_member()
        member["communication_disabled_until"] = "2999-01-01T00:00:00+00:00"
        self.get_member.return_value = Ok(member)
        self.error(
            self.adopt(ADOPT_ROLE, confirm=True), 403, "discord_authority_required"
        )

    def test_owner_or_administrator_passes(self) -> None:
        self.get_member.return_value = Ok(actor_member(ADMINISTRATOR_ROLE))
        self.config(self.adopt(ADOPT_ROLE, confirm=True), 201)
        self.get_member.return_value = Ok(
            {"user": {"id": "920000000000000008"}, "roles": []}
        )
        self.config(self.adopt(SPARE_ROLE, which="admin", confirm=True), 201)


class CategoryAdoptTests(DsmViewTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.arm(scenario(roles=extra_roles()))
        self.row = self.verified(admin_role_id=ADMIN_ROLE, staff_role_id=STAFF_ROLE)
        self.url = self.base + "categories/"

    def adopt(self, channel_id: str, **extra: Any) -> Any:
        return self.client.post(
            self.url,
            {"mode": "adopt", "channel_id": channel_id, **extra},
            format="json",
        )

    def test_category_adopt_type_and_guild_validation(self) -> None:
        self.error(self.adopt(TEXT, confirm=True), 409, "not_category")
        self.error(self.adopt("920000000000000089", confirm=True), 400, "unknown_id")
        other = Organization.objects.create(name="Cat Other", owner=self.outsider)
        other_row = DiscordServerManagement.objects.create(
            organization=other, guild_id=G, verified_at=timezone.now()
        )
        DiscordManagedCategory.objects.create(
            management=other_row,
            guild_id=G,
            channel_id=OTHER_CATEGORY,
            origin="adopted",
        )
        self.error(self.adopt(OTHER_CATEGORY, confirm=True), 409, "category_in_use")

    def test_category_adopt_without_move_members_mask_cut(self) -> None:
        self.arm(
            scenario(
                roles=[
                    *extra_roles(),
                    role(
                        LOW_ROLE,
                        "No Move",
                        7,
                        bits(
                            F.VIEW_CHANNEL,
                            F.CONNECT,
                            F.MANAGE_CHANNELS,
                            F.MANAGE_ROLES,
                        ),
                    ),
                ]
            )
        )
        self.get_member.return_value = Ok(actor_member(LOW_ROLE))
        body = self.error(self.adopt(CATEGORY), 409, "confirm_required")
        self.assertIn("MOVE_MEMBERS", body["confirm"]["unauthorized_bits"])
        body = self.config(self.adopt(CATEGORY, confirm=True), 201)
        category = DiscordManagedCategory.objects.get(channel_id=CATEGORY)
        self.assertFalse(int(category.authorized_mask) & BIT[F.MOVE_MEMBERS])
        self.assertIn("MOVE_MEMBERS", body["categories"][0]["bits_not_authorized"])

    def test_child_where_actor_lacks_category_bit_is_excluded(self) -> None:
        channels = scenario()[f"/guilds/{G}/channels"]
        for entry in channels:
            if entry["id"] == VOICE:
                entry["permission_overwrites"] = [
                    overwrite(ACTOR_ROLE, deny=BIT[F.MOVE_MEMBERS])
                ]
        self.arm(scenario(roles=extra_roles(), channels=channels))
        self.config(self.adopt(CATEGORY, confirm=True), 201)
        category = DiscordManagedCategory.objects.get(channel_id=CATEGORY)
        self.assertTrue(int(category.authorized_mask) & BIT[F.MOVE_MEMBERS])
        self.assertIn(VOICE, category.excluded_channel_ids)

    def test_include_requires_every_category_bit_on_child(self) -> None:
        self.config(self.adopt(CATEGORY, confirm=True), 201)
        category = DiscordManagedCategory.objects.get(channel_id=CATEGORY)
        channels = scenario()[f"/guilds/{G}/channels"]
        for entry in channels:
            if entry["id"] == PRIVATE:
                entry["permission_overwrites"].append(
                    overwrite(
                        ACTOR_ROLE,
                        allow=BIT[F.VIEW_CHANNEL],
                        deny=BIT[F.MOVE_MEMBERS],
                    )
                )
        self.arm(scenario(roles=extra_roles(), channels=channels))
        self.error(
            self.client.post(
                f"{self.base}categories/{category.pk}/include/",
                {"channel_id": PRIVATE},
                format="json",
            ),
            403,
            "discord_authority_required",
        )

    def test_private_child_excluded(self) -> None:
        body = self.error(self.adopt(CATEGORY), 409, "confirm_required")
        self.assertEqual(
            body["confirm"]["excluded_channels"],
            [{"id": PRIVATE, "name": "Private Voice"}],
        )
        body = self.config(self.adopt(CATEGORY, confirm=True), 201)
        self.assertEqual(
            body["categories"][0]["excluded_channels"],
            [{"id": PRIVATE, "name": "Private Voice"}],
        )
        category = DiscordManagedCategory.objects.get(channel_id=CATEGORY)
        self.assertEqual(category.excluded_channel_ids, [PRIVATE])
        self.assertEqual(
            int(category.authorized_mask) & BIT[F.MOVE_MEMBERS], BIT[F.MOVE_MEMBERS]
        )

    def test_replaced_overwrites_listed(self) -> None:
        channels = scenario()[f"/guilds/{G}/channels"]
        for entry in channels:
            if entry["id"] == VOICE:
                entry["permission_overwrites"] = [
                    overwrite(STAFF_ROLE, deny=BIT[F.SPEAK])
                ]
        self.arm(scenario(roles=extra_roles(), channels=channels))
        body = self.error(self.adopt(CATEGORY), 409, "confirm_required")
        self.assertEqual(
            body["confirm"]["replaced_overwrites"],
            [{"id": VOICE, "name": "Team 1 Voice"}],
        )

    def test_actor_without_category_authority_403(self) -> None:
        self.get_member.return_value = Ok(actor_member(WEAK_ROLE))
        self.error(
            self.adopt(CATEGORY, confirm=True), 403, "discord_authority_required"
        )

    def test_include_rejects_child_moved_out_of_managed_category(self) -> None:
        self.config(self.adopt(CATEGORY, confirm=True), 201)
        category = DiscordManagedCategory.objects.get(channel_id=CATEGORY)
        data = scenario(roles=extra_roles())
        for entry in data[f"/guilds/{G}/channels"]:
            if entry["id"] == PRIVATE:
                entry["parent_id"] = OTHER_CATEGORY
        self.arm(data)
        self.get_member.return_value = Ok(actor_member(ADMINISTRATOR_ROLE))
        self.error(
            self.client.post(
                f"{self.base}categories/{category.pk}/include/",
                {"channel_id": PRIVATE},
                format="json",
            ),
            400,
            "unknown_id",
        )
        category.refresh_from_db()
        self.assertIn(PRIVATE, category.excluded_channel_ids)

    def test_include_endpoint_requires_child_authority(self) -> None:
        self.config(self.adopt(CATEGORY, confirm=True), 201)
        category = DiscordManagedCategory.objects.get(channel_id=CATEGORY)
        url = f"{self.base}categories/{category.pk}/include/"
        self.error(
            self.client.post(url, {"channel_id": VOICE}, format="json"),
            400,
            "unknown_id",
        )
        self.get_member.return_value = Ok(actor_member(WEAK_ROLE))
        self.error(
            self.client.post(url, {"channel_id": PRIVATE}, format="json"),
            403,
            "discord_authority_required",
        )
        self.get_member.return_value = Ok(actor_member(ADMINISTRATOR_ROLE))
        body = self.config(
            self.client.post(url, {"channel_id": PRIVATE}, format="json")
        )
        self.assertEqual(body["categories"][0]["excluded_channels"], [])
        category.refresh_from_db()
        self.assertEqual(category.approved_private_channel_ids, [PRIVATE])
        self.assertTrue(
            OrgLog.objects.nocache().filter(action="discord_category_include").exists()
        )


class PermissionWideningTests(DsmViewTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.arm(scenario(roles=extra_roles()))
        self.row = self.ready()
        self.category = self.row.categories.get()
        narrow = MANAGEABLE_OVERWRITE_MASK & ~BIT[F.MANAGE_CHANNELS]
        DiscordManagedCategory.objects.filter(pk=self.category.pk).update(
            authorized_mask=str(narrow)
        )

    def widen(self) -> Any:
        return self.client.patch(
            self.base,
            {
                "staff_permissions": [
                    "VIEW_CHANNEL",
                    "CONNECT",
                    "SPEAK",
                    "MOVE_MEMBERS",
                    "MUTE_MEMBERS",
                    "DEAFEN_MEMBERS",
                    "MANAGE_CHANNELS",
                ]
            },
            format="json",
        )

    def test_widening_without_discord_link_reports_bits_not_authorized(self) -> None:
        self.client.force_authenticate(self.owner)
        body = self.config(self.widen())
        self.assertIn("MANAGE_CHANNELS", body["categories"][0]["bits_not_authorized"])
        self.assertIn("MANAGE_CHANNELS", body["staff_role"]["permissions"])
        self.category.refresh_from_db()
        self.assertFalse(int(self.category.authorized_mask) & BIT[F.MANAGE_CHANNELS])
        self.assertFalse(
            OrgLog.objects.nocache()
            .filter(action="discord_permissions_authorized")
            .exists()
        )

    def test_widening_capped_by_managed_child_authority(self) -> None:
        channels = scenario()[f"/guilds/{G}/channels"]
        for entry in channels:
            if entry["id"] == VOICE:
                entry["permission_overwrites"] = [
                    overwrite(ACTOR_ROLE, deny=BIT[F.MANAGE_CHANNELS])
                ]
        self.arm(scenario(roles=extra_roles(), channels=channels))
        self.config(self.widen())
        self.category.refresh_from_db()
        self.assertFalse(int(self.category.authorized_mask) & BIT[F.MANAGE_CHANNELS])

    def test_widening_with_authority_extends_mask_and_logs(self) -> None:
        body = self.config(self.widen())
        self.assertNotIn(
            "MANAGE_CHANNELS", body["categories"][0]["bits_not_authorized"]
        )
        self.category.refresh_from_db()
        self.assertTrue(int(self.category.authorized_mask) & BIT[F.MANAGE_CHANNELS])
        log = OrgLog.objects.nocache().get(action="discord_permissions_authorized")
        self.assertEqual(log.details["category_id"], CATEGORY)
        self.assertIn("MANAGE_CHANNELS", log.details["added"])
        self.get_member.assert_called_with(G, ACTOR)
