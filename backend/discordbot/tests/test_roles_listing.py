from typing import Any
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from discordbot.tests.dsm_view_support import (
    ADOPT_ROLE,
    BOT_ROLE,
    HIGH_ROLE,
    LOCMEM,
    MANAGED_ROLE,
    G,
    scenario,
)
from org.models import Organization


def _raw_roles() -> list[dict[str, Any]]:
    return [{**r, "color": 0} for r in scenario()[f"/guilds/{G}"]["roles"]]


@override_settings(TEST=True, DISCORD_BOT_TOKEN="t", CACHES=LOCMEM)
class RolesListingTest(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.staff = CustomUser.objects.create_user(
            username="roles_staff", password="x"
        )
        self.org = Organization.objects.create(
            name="Roles Org", owner=self.staff, discord_server_id=G
        )
        self.client = APIClient()
        self.client.force_authenticate(self.staff)
        self.url = f"/api/discord/organizations/{self.org.pk}/roles/"
        response = MagicMock(status_code=200)
        response.json.return_value = _raw_roles()
        response.raise_for_status.return_value = None
        patcher = patch("discordbot.services.roles.requests.get", return_value=response)
        self.addCleanup(patcher.stop)
        patcher.start()

    def roles(self) -> dict[str, dict[str, Any]]:
        res = self.client.get(self.url)
        self.assertEqual(res.status_code, 200, res.content)
        return {r["id"]: r for r in res.json()["roles"]}

    def test_permissions_and_above_bot(self) -> None:
        cache.set(f"discord_perm_fixture:{G}", scenario())
        roles = self.roles()
        self.assertNotIn(G, roles)
        self.assertNotIn(BOT_ROLE, roles)
        self.assertNotIn(MANAGED_ROLE, roles)
        self.assertIs(roles[ADOPT_ROLE]["above_bot"], False)
        self.assertIs(roles[HIGH_ROLE]["above_bot"], True)
        self.assertEqual(roles[ADOPT_ROLE]["permissions"], "0")
        self.assertNotEqual(roles["920000000000000016"]["permissions"], "0")

    def test_unknown_bot_position_marks_above_bot(self) -> None:
        fixture = scenario()
        fixture["/users/@me"] = {"status": 404}
        cache.set(f"discord_perm_fixture:{G}", fixture)
        roles = self.roles()
        self.assertTrue(all(r["above_bot"] for r in roles.values()))
