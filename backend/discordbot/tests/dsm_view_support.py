from typing import Any
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APITestCase
from social_django.models import UserSocialAuth

from app.models import CustomUser
from discordbot.models import DiscordManagedCategory, DiscordServerManagement
from discordbot.permissions.flags import BIT
from discordbot.permissions.flags import PermissionFlag as F
from discordbot.permissions.reader import invalidate_guild_snapshots
from discordbot.server_management import discord_api
from discordbot.server_management.discord_api import Ok
from discordbot.server_management.schemas import (
    ServerManagementConfig,
    ServerManagementError,
)
from org.models import Organization

G = "920000000000000001"
BOT = "920000000000000002"
BOT_ROLE = "920000000000000003"
ADMIN_ROLE = "920000000000000004"
STAFF_ROLE = "920000000000000005"
CATEGORY = "920000000000000006"
OTHER_CATEGORY = "920000000000000007"
OWNER = "920000000000000008"
OTHER_GUILD = "920000000000000009"
TEXT = "920000000000000010"
VOICE = "920000000000000011"
PRIVATE = "920000000000000012"
ADOPT_ROLE = "920000000000000013"
HIGH_ROLE = "920000000000000014"
MANAGED_ROLE = "920000000000000015"
ACTOR_ROLE = "920000000000000016"
ACTOR = "920000000000000017"
NEW_ID = "920000000000000099"
LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "test-dsm-views",
    }
}


def bits(*flags: F) -> int:
    return sum(BIT[flag] for flag in flags)


BOT_GRANTS = (
    F.VIEW_CHANNEL,
    F.CONNECT,
    F.SPEAK,
    F.MOVE_MEMBERS,
    F.MUTE_MEMBERS,
    F.DEAFEN_MEMBERS,
    F.MANAGE_CHANNELS,
    F.MANAGE_ROLES,
    F.SEND_MESSAGES,
    F.READ_MESSAGE_HISTORY,
)
ACTOR_GRANTS = (
    F.VIEW_CHANNEL,
    F.CONNECT,
    F.MANAGE_CHANNELS,
    F.MANAGE_ROLES,
    F.MOVE_MEMBERS,
)


def role(
    role_id: str, name: str, position: int, permissions: int = 0, managed: bool = False
) -> dict[str, Any]:
    return {
        "id": role_id,
        "name": name,
        "position": position,
        "permissions": str(permissions),
        "mentionable": False,
        "managed": managed,
    }


def channel(
    channel_id: str,
    name: str,
    kind: int,
    parent: str | None = None,
    overwrites: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": channel_id,
        "guild_id": G,
        "type": kind,
        "name": name,
        "parent_id": parent,
        "permission_overwrites": overwrites or [],
    }


def overwrite(target: str, allow: int = 0, deny: int = 0) -> dict[str, Any]:
    return {"id": target, "type": 0, "allow": str(allow), "deny": str(deny)}


def scenario(
    *,
    roles: list[dict[str, Any]] | None = None,
    channels: list[dict[str, Any]] | None = None,
    bot_grants: int | None = None,
) -> dict[str, Any]:
    return {
        "/users/@me": {"id": BOT},
        f"/guilds/{G}": {
            "id": G,
            "owner_id": OWNER,
            "roles": [
                role(G, "@everyone", 0),
                role(
                    BOT_ROLE,
                    "Bots",
                    10,
                    bits(*BOT_GRANTS) if bot_grants is None else bot_grants,
                    managed=True,
                ),
                role(ADMIN_ROLE, "DF Admin", 1),
                role(STAFF_ROLE, "DF Staff", 2),
                role(ADOPT_ROLE, "Casters", 3),
                role(HIGH_ROLE, "Moderators", 12),
                role(MANAGED_ROLE, "Other Bot", 4, managed=True),
                role(ACTOR_ROLE, "Helpers", 8, bits(*ACTOR_GRANTS)),
                *(roles or []),
            ],
        },
        f"/guilds/{G}/members/{BOT}": {
            "user": {"id": BOT},
            "roles": [BOT_ROLE],
            "communication_disabled_until": None,
        },
        f"/guilds/{G}/channels": channels
        if channels is not None
        else [
            channel(CATEGORY, "Tournament Category", 4),
            channel(VOICE, "Team 1 Voice", 2, CATEGORY),
            channel(
                PRIVATE,
                "Private Voice",
                2,
                CATEGORY,
                [overwrite(G, deny=BIT[F.VIEW_CHANNEL])],
            ),
            channel(OTHER_CATEGORY, "Other Category", 4),
            channel(TEXT, "Lobby", 0),
        ],
    }


def actor_member(*role_ids: str) -> dict[str, Any]:
    return {"user": {"id": ACTOR}, "roles": list(role_ids or [ACTOR_ROLE])}


@override_settings(TEST=True, DISCORD_BOT_TOKEN="synthetic", CACHES=LOCMEM)
class DsmViewTestCase(APITestCase):
    owner: CustomUser
    admin: CustomUser
    staff: CustomUser
    outsider: CustomUser
    site_admin: CustomUser
    org: Organization

    @classmethod
    def setUpTestData(cls) -> None:
        cls.owner = CustomUser.objects.create_user(username="dsmv_owner", password="x")
        cls.admin = CustomUser.objects.create_user(
            username="dsmv_admin", password="x", discordId=ACTOR
        )
        cls.staff = CustomUser.objects.create_user(username="dsmv_staff", password="x")
        cls.outsider = CustomUser.objects.create_user(
            username="dsmv_outsider", password="x"
        )
        cls.site_admin = CustomUser.objects.create_user(
            username="dsmv_site_admin", password="x", is_staff=True, is_superuser=True
        )
        cls.org = Organization.objects.create(
            name="Views Org", owner=cls.owner, discord_server_id=G
        )
        cls.org.admins.add(cls.admin)
        cls.org.staff.add(cls.staff)
        UserSocialAuth.objects.create(user=cls.admin, provider="discord", uid=ACTOR)

    def setUp(self) -> None:
        cache.clear()
        self.arm(scenario())
        self.base = f"/api/discord/organizations/{self.org.pk}/server-management/"
        self.client.force_authenticate(self.admin)
        self.patches: list[Any] = []
        self.enqueue = mock.MagicMock()
        for module in ("config", "roles", "categories"):
            self.patch(
                f"discordbot.server_management.views.{module}.enqueue_on_commit",
                new=self.enqueue,
            )
        self.enqueue_sync = self.patch(
            "discordbot.server_management.views.operations.enqueue_management_sync"
        )
        self.enqueue_revocations = self.patch(
            "discordbot.server_management.lifecycle.enqueue_revocations_on_commit"
        )
        self.get_member = self.patch_api("get_member", Ok(actor_member()))
        self.list_members = self.patch_api("list_members", Ok([]))

    def patch(self, target: str, **kwargs: Any) -> mock.MagicMock:
        patcher = mock.patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def patch_api(self, name: str, value: Any) -> mock.MagicMock:
        patcher = mock.patch.object(discord_api, name, return_value=value)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def arm(self, value: dict[str, Any]) -> None:
        cache.set(f"discord_perm_fixture:{G}", value)
        invalidate_guild_snapshots(G)

    def verified(self, **fields: Any) -> DiscordServerManagement:
        defaults: dict[str, Any] = {
            "guild_id": G,
            "verified_at": timezone.now(),
        }
        defaults.update(fields)
        return DiscordServerManagement.objects.create(organization=self.org, **defaults)

    def ready(self, **fields: Any) -> DiscordServerManagement:
        row = self.verified(
            **{
                "admin_role_id": ADMIN_ROLE,
                "staff_role_id": STAFF_ROLE,
                "admin_role_origin": "created",
                "staff_role_origin": "created",
                **fields,
            }
        )
        DiscordManagedCategory.objects.create(
            management=row,
            guild_id=G,
            channel_id=CATEGORY,
            name="Tournament Category",
            origin=DiscordManagedCategory.Origin.ADOPTED,
        )
        return row

    def config(self, response: Response, status: int = 200) -> dict[str, Any]:
        self.assertEqual(response.status_code, status, response.content)
        ServerManagementConfig.model_validate(response.json())
        return response.json()

    def error(self, response: Response, status: int, code: str) -> dict[str, Any]:
        self.assertEqual(response.status_code, status, response.content)
        body = ServerManagementError.model_validate(response.json())
        self.assertEqual(body.code, code, response.content)
        return response.json()
