from typing import Any

from django.core.cache import cache
from django.db.models import QuerySet
from django.test import override_settings
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APITestCase

from app.models import CustomUser
from discordbot.models import DiscordManagedCategory, DiscordServerManagement
from discordbot.permissions.flags import BIT
from discordbot.permissions.flags import PermissionFlag as F
from discordbot.permissions.schemas import PermissionChecksResponse
from discordbot.server_management.schemas import ServerManagementError
from org.models import Organization

G = "910000000000000001"
BOT = "910000000000000002"
BOT_ROLE = "910000000000000003"
ADMIN_ROLE = "910000000000000004"
STAFF_ROLE = "910000000000000005"
CATEGORY = "910000000000000006"
OTHER_CATEGORY = "910000000000000007"
OWNER = "910000000000000008"
OTHER_GUILD = "910000000000000009"
TEXT = "910000000000000010"
CHILD_BASE = 910000000000000100
CHILD_COUNT = 25


def _bits(*flags: F) -> str:
    return str(sum(BIT[flag] for flag in flags))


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


def _role(
    role_id: str,
    name: str,
    position: int,
    permissions: str = "0",
    managed: bool = False,
) -> dict[str, Any]:
    return {
        "id": role_id,
        "name": name,
        "position": position,
        "permissions": permissions,
        "mentionable": False,
        "managed": managed,
    }


def _channel(
    channel_id: str, name: str, kind: int, parent: str | None = None
) -> dict[str, Any]:
    return {
        "id": channel_id,
        "guild_id": G,
        "type": kind,
        "name": name,
        "parent_id": parent,
        "permission_overwrites": [],
    }


def management_scenario(*, admin_position: int = 1) -> dict[str, Any]:
    children = [
        _channel(str(CHILD_BASE + i), f"Team {i + 1} Voice", 2, CATEGORY)
        for i in range(CHILD_COUNT)
    ]
    return {
        "/users/@me": {"id": BOT},
        f"/guilds/{G}": {
            "id": G,
            "owner_id": OWNER,
            "roles": [
                _role(G, "@everyone", 0),
                _role(BOT_ROLE, "Bots", 10, _bits(*BOT_GRANTS), managed=True),
                _role(ADMIN_ROLE, "DF Admin", admin_position),
                _role(STAFF_ROLE, "DF Staff", 2),
            ],
        },
        f"/guilds/{G}/members/{BOT}": {
            "user": {"id": BOT},
            "roles": [BOT_ROLE],
            "communication_disabled_until": None,
        },
        f"/guilds/{G}/channels": [
            _channel(CATEGORY, "Tournament Category", 4),
            _channel(OTHER_CATEGORY, "Other Category", 4),
            _channel(TEXT, "Lobby", 0),
            *children,
        ],
    }


@override_settings(
    TEST=True,
    DISCORD_BOT_TOKEN="synthetic",
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "test-dsm-checks",
        }
    },
)
class ManagementChecksTests(APITestCase):
    admin: CustomUser
    staff: CustomUser
    outsider: CustomUser
    org: Organization

    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = CustomUser.objects.create_user(username="dsm_admin", password="x")
        cls.staff = CustomUser.objects.create_user(username="dsm_staff", password="x")
        cls.outsider = CustomUser.objects.create_user(
            username="dsm_outsider", password="x"
        )
        cls.org = Organization.objects.create(name="Checks Org", discord_server_id=G)
        cls.org.admins.add(cls.admin)
        cls.org.staff.add(cls.staff)

    def setUp(self) -> None:
        cache.clear()
        cache.set(f"discord_perm_fixture:{G}", management_scenario())
        self.management = DiscordServerManagement.objects.create(
            organization=self.org,
            guild_id=G,
            verified_at=timezone.now(),
            admin_role_id=ADMIN_ROLE,
            staff_role_id=STAFF_ROLE,
        )
        DiscordManagedCategory.objects.create(
            management=self.management,
            guild_id=G,
            channel_id=CATEGORY,
            name="Tournament Category",
            origin=DiscordManagedCategory.Origin.ADOPTED,
        )
        self.url: str = (
            f"/api/discord/organizations/{self.org.pk}/server-management/checks/"
        )
        self.client.force_authenticate(self.staff)

    def results(self, response: Response) -> dict[str, Any]:
        self.assertEqual(response.status_code, 200, response.content)
        PermissionChecksResponse.model_validate(response.json())
        return {c["key"]: c for c in response.json()["checks"]}

    def assert_no_names(self, response: Response) -> None:
        body = response.content.decode()
        for name in ("DF Admin", "DF Staff", "Tournament Category", "Bots", G):
            self.assertNotIn(name, body)

    def test_staff_can_read_checks(self) -> None:
        results = self.results(self.client.get(self.url))
        self.assertEqual(results["server-manage-roles"]["status"], "verified", results)
        self.assertEqual(results["server-move-members"]["status"], "verified")
        self.assertEqual(results["server-manage-channels"]["status"], "verified")

    def test_admin_and_staff_access_outsider_403(self) -> None:
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.client.force_authenticate(self.outsider)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "not_permitted")
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_outsider_403(self) -> None:
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.client.post(self.url, {}, format="json").status_code, 403)

    def test_unverified_guild_409(self) -> None:
        DiscordServerManagement.objects.filter(pk=self.management.pk).update(
            guild_id=None, verified_at=None
        )
        for response in (
            self.client.get(self.url),
            self.client.post(self.url, {}, format="json"),
        ):
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()["code"], "unverified_guild")
            self.assert_no_names(response)

    def test_unverified_guild_409_without_row(self) -> None:
        self.management.delete()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "unverified_guild")

    def test_stale_config_409(self) -> None:
        QuerySet.update(
            Organization.objects.filter(pk=self.org.pk), discord_server_id=OTHER_GUILD
        )
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "stale_config")
        self.assert_no_names(response)
        self.assertNotIn(OTHER_GUILD, response.content.decode())

    def test_draft_unknown_id_400(self) -> None:
        for body in (
            {"admin_role_id": "910000000000000999"},
            {"staff_role_id": G},
            {"category_ids": ["910000000000000999"]},
            {"category_ids": [TEXT]},
        ):
            with self.subTest(body=body):
                response = self.client.post(self.url, body, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "unknown_id")

    def test_missing_org_uses_typed_404(self) -> None:
        response = self.client.get(
            "/api/discord/organizations/999999/server-management/checks/"
        )
        self.assertEqual(response.status_code, 404)
        ServerManagementError.model_validate(response.json())
        self.assertEqual(response.json()["code"], "not_found")

    def test_invalid_draft_matches_error_schema(self) -> None:
        response = self.client.post(self.url, {"category_ids": ["x"]}, format="json")
        self.assertEqual(response.status_code, 400)
        body = ServerManagementError.model_validate(response.json())
        self.assertTrue(body.errors)

    def test_draft_rejects_unmanageable_permissions(self) -> None:
        response = self.client.post(
            self.url, {"admin_permissions": ["ADMINISTRATOR"]}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "invalid_permissions")
        response = self.client.post(self.url, {"guild_id": G}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "invalid_request")

    def test_descriptors_three_guild_one_per_category_and_failing_children(
        self,
    ) -> None:
        results = self.results(self.client.get(self.url))
        children = [k for k in results if k.startswith("channel-")]
        self.assertEqual(len(children), 20)
        self.assertEqual(children, [f"channel-{CHILD_BASE + i}" for i in range(20)])
        self.assertEqual(
            {k for k in results if not k.startswith("channel-")},
            {
                "server-manage-roles",
                "server-manage-channels",
                "server-move-members",
                f"category-{CATEGORY}",
            },
        )
        for key in children:
            self.assertEqual(results[key]["status"], "missing_permissions")
            self.assertEqual(results[key]["action"], "voice_channel_manage")
        category = results[f"category-{CATEGORY}"]
        self.assertEqual(category["status"], "missing_permissions")
        [blocker] = category["blockers"]
        self.assertEqual(blocker["code"], "manage_permissions_requires_overwrite")
        self.assertEqual(blocker["detail"], f"{CHILD_COUNT} channels")
        self.assertEqual(len(blocker["channels"]), 20)
        self.assertIn("MANAGE_ROLES", category["required_all"])

    def test_staff_bits_only_draft_verifies_children(self) -> None:
        results = self.results(
            self.client.post(
                self.url,
                {"admin_permissions": ["VIEW_CHANNEL", "CONNECT", "MOVE_MEMBERS"]},
                format="json",
            )
        )
        self.assertFalse([k for k in results if k.startswith("channel-")])
        self.assertEqual(results[f"category-{CATEGORY}"]["status"], "verified")

    def test_draft_category_is_checked_before_save(self) -> None:
        results = self.results(
            self.client.post(
                self.url, {"category_ids": [OTHER_CATEGORY]}, format="json"
            )
        )
        self.assertIn(f"category-{OTHER_CATEGORY}", results)
        self.assertNotIn(f"category-{CATEGORY}", results)
        self.assertEqual(
            results[f"category-{OTHER_CATEGORY}"]["destination"]["name"],
            "Other Category",
        )

    def test_role_above_bot_reported_with_names(self) -> None:
        cache.set(f"discord_perm_fixture:{G}", management_scenario(admin_position=20))
        results = self.results(self.client.get(self.url))
        check = results["server-manage-roles"]
        self.assertEqual(check["status"], "missing_permissions")
        [blocker] = check["blockers"]
        self.assertEqual(blocker["code"], "role_above_bot")
        self.assertEqual(blocker["role_id"], ADMIN_ROLE)
        self.assertEqual(blocker["role_name"], "DF Admin")
        self.assertEqual(blocker["bot_role_name"], "Bots")

    def test_adopt_draft_reports_outside_overwrites(self) -> None:
        data = management_scenario()
        roles = data[f"/guilds/{G}"]["roles"]
        roles.append(_role("910000000000000011", "Casters", 3))
        for channel in data[f"/guilds/{G}/channels"]:
            if channel["id"] == TEXT:
                channel["permission_overwrites"].append(
                    {
                        "id": "910000000000000011",
                        "type": 0,
                        "allow": _bits(F.SEND_MESSAGES),
                        "deny": "0",
                    }
                )
        cache.set(f"discord_perm_fixture:{G}", data)
        results = self.results(
            self.client.post(
                self.url, {"staff_role_id": "910000000000000011"}, format="json"
            )
        )
        codes = {b["code"]: b for b in results["server-manage-roles"]["blockers"]}
        self.assertEqual(codes["role_has_overwrites"]["channels"], ["Lobby"])
        self.assertEqual(
            results["server-manage-roles"]["status"], "missing_permissions"
        )

    def test_inherited_category_overwrite_beyond_bot(self) -> None:
        data = management_scenario()
        for channel in data[f"/guilds/{G}/channels"]:
            if channel["id"] == CATEGORY:
                channel["permission_overwrites"].append(
                    {"id": G, "type": 0, "allow": "0", "deny": _bits(F.KICK_MEMBERS)}
                )
        cache.set(f"discord_perm_fixture:{G}", data)
        results = self.results(self.client.get(self.url))
        codes = [b["code"] for b in results[f"category-{CATEGORY}"]["blockers"]]
        self.assertIn("category_overwrites_exceed_bot", codes)

    def test_refresh_uses_throttle(self) -> None:
        states = [
            self.results(self.client.get(self.url, {"refresh": "true"}))[
                "server-manage-roles"
            ]["refresh_state"]
            for _ in range(6)
        ]
        self.assertNotEqual(states[0], "throttled")
        self.assertEqual(states[-1], "throttled")
