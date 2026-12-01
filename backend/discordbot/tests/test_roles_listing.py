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


@override_settings(DISCORD_BOT_TOKEN="t", CACHES=LOCMEM)
class RolesListingTest(TestCase):
    def setUp(self) -> None:
        cache.clear()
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
