from typing import Any
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from discordbot.services.roles import invalidate_guild_roles
from org.models import Organization

GUILD = "900000000000000001"
LOCMEM = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "test_roles_listing",
    }
}
RAW_ROLES: list[dict[str, Any]] = [
    {"id": GUILD, "name": "@everyone", "color": 0},
    {"id": "2", "name": "Managed", "color": 0, "managed": True},
    {"id": "3", "name": "Member", "color": 0},
    {"id": "4", "name": "Moderator", "color": 0, "permissions": "8"},
    {"id": "5", "name": "Participant", "color": 0, "permissions": None},
]


@override_settings(TEST=True, DISCORD_BOT_TOKEN="t", CACHES=LOCMEM)
class RolesListingTest(TestCase):
    def setUp(self) -> None:
        cache.clear()
        cache.set(f"discord_perm_fixture:{GUILD}", {})
        self.staff: CustomUser = CustomUser.objects.create_user(
            username="roles_staff", password="x"
        )
        self.org: Organization = Organization.objects.create(
            name="Roles Org", owner=self.staff, discord_server_id=GUILD
        )
        self.client: APIClient = APIClient()
        self.client.force_authenticate(self.staff)
        self.url: str = f"/api/discord/organizations/{self.org.pk}/roles/"
        response = MagicMock(status_code=200)
        response.json.return_value = RAW_ROLES
        response.raise_for_status.return_value = None
        self.get: MagicMock = self.enterContext(
            patch("discordbot.services.roles.requests.get", return_value=response)
        )

    def roles(self, **params: str) -> dict[str, dict[str, Any]]:
        res = self.client.get(self.url, params)
        self.assertEqual(res.status_code, 200, res.content)
        return {r["id"]: r for r in res.json()["roles"]}

    def test_permissions_and_role_filtering(self) -> None:
        roles = self.roles()
        self.assertEqual(set(roles), {"3", "4", "5"})
        self.assertEqual(roles["3"]["permissions"], "0")
        self.assertEqual(roles["4"]["permissions"], "8")
        self.assertEqual(roles["5"]["permissions"], "0")

    def test_invalidate_roles_refetches_only_target_guild(self) -> None:
        self.roles()
        cache.set("discord_roles_other", [{"id": "other"}])
        invalidate_guild_roles(GUILD)
        self.assertIsNone(cache.get(f"discord_roles_{GUILD}"))
        self.assertEqual(cache.get("discord_roles_other"), [{"id": "other"}])
        self.roles()
        self.assertEqual(self.get.call_count, 2)

    def test_refresh_refetches_roles(self) -> None:
        self.roles()
        self.roles()
        self.assertEqual(self.get.call_count, 1)
        self.roles(refresh="true")
        self.assertEqual(self.get.call_count, 2)


HIERARCHY_GUILD = "930000000000000001"
BOT = "930000000000000002"
BOT_ROLE = "930000000000000003"
LOW_ROLE = "930000000000000004"
HIGH_ROLE = "930000000000000005"
OWNER = "930000000000000006"


def _role(
    role_id: str, name: str, position: int, managed: bool = False
) -> dict[str, Any]:
    return {
        "id": role_id,
        "name": name,
        "color": 0,
        "position": position,
        "permissions": "0",
        "mentionable": False,
        "managed": managed,
    }


HIERARCHY_ROLES: list[dict[str, Any]] = [
    _role(HIERARCHY_GUILD, "@everyone", 0),
    _role(BOT_ROLE, "Bots", 5, managed=True),
    _role(LOW_ROLE, "Casters", 2),
    _role(HIGH_ROLE, "Moderators", 9),
]


def _scenario(owner_id: str = OWNER) -> dict[str, Any]:
    return {
        "/users/@me": {"id": BOT},
        f"/guilds/{HIERARCHY_GUILD}": {
            "id": HIERARCHY_GUILD,
            "owner_id": owner_id,
            "roles": HIERARCHY_ROLES,
        },
        f"/guilds/{HIERARCHY_GUILD}/members/{BOT}": {
            "user": {"id": BOT},
            "roles": [BOT_ROLE],
            "communication_disabled_until": None,
        },
    }


@override_settings(TEST=True, DISCORD_BOT_TOKEN="t", CACHES=LOCMEM)
class RolesAboveBotTest(TestCase):
    def setUp(self) -> None:
        cache.clear()
        staff = CustomUser.objects.create_user(username="above_staff", password="x")
        org = Organization.objects.create(
            name="Above Bot Org", owner=staff, discord_server_id=HIERARCHY_GUILD
        )
        self.client: APIClient = APIClient()
        self.client.force_authenticate(staff)
        self.url: str = f"/api/discord/organizations/{org.pk}/roles/"
        response = MagicMock(status_code=200)
        response.json.return_value = HIERARCHY_ROLES
        response.raise_for_status.return_value = None
        self.enterContext(
            patch("discordbot.services.roles.requests.get", return_value=response)
        )

    def above_bot(self) -> dict[str, bool]:
        res = self.client.get(self.url)
        self.assertEqual(res.status_code, 200, res.content)
        return {r["id"]: r["above_bot"] for r in res.json()["roles"]}

    def test_marks_roles_above_the_bot_top_role(self) -> None:
        cache.set(f"discord_perm_fixture:{HIERARCHY_GUILD}", _scenario())
        self.assertEqual(self.above_bot(), {LOW_ROLE: False, HIGH_ROLE: True})

    def test_owner_bot_is_never_below(self) -> None:
        cache.set(f"discord_perm_fixture:{HIERARCHY_GUILD}", _scenario(BOT))
        self.assertEqual(self.above_bot(), {LOW_ROLE: False, HIGH_ROLE: False})

    def test_unknown_bot_position_marks_above_bot(self) -> None:
        fixture = _scenario()
        fixture["/users/@me"] = {"status": 404}
        cache.set(f"discord_perm_fixture:{HIERARCHY_GUILD}", fixture)
        self.assertEqual(self.above_bot(), {LOW_ROLE: True, HIGH_ROLE: True})

    def test_upstream_guild_error_marks_every_role_above_bot(self) -> None:
        fixture = _scenario()
        fixture[f"/guilds/{HIERARCHY_GUILD}"] = {"status": 500}
        cache.set(f"discord_perm_fixture:{HIERARCHY_GUILD}", fixture)
        self.assertEqual(self.above_bot(), {LOW_ROLE: True, HIGH_ROLE: True})

    def test_malformed_legacy_server_id_marks_every_role_above_bot(self) -> None:
        Organization.objects.filter(discord_server_id=HIERARCHY_GUILD).update(
            discord_server_id="legacy-server"
        )
        self.assertEqual(
            self.above_bot(),
            {HIERARCHY_GUILD: True, LOW_ROLE: True, HIGH_ROLE: True},
        )
