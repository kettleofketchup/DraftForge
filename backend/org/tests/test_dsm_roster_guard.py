from typing import Any
from unittest import mock

from django.test import TestCase
from rest_framework.test import APIClient

from app.models import CustomUser
from discordbot.models import DiscordServerManagement
from org.models import Organization
from org.views_admin_team import ROSTER_GUARD_TEXT


class RosterGuardTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("discordbot.server_management.hooks.enqueue_on_commit")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.owner = CustomUser.objects.create_user(
            username="guard_owner", password="x"
        )
        self.admin = CustomUser.objects.create_user(
            username="guard_admin", password="x"
        )
        self.staff = CustomUser.objects.create_user(
            username="guard_staff", password="x"
        )
        self.site_admin = CustomUser.objects.create_user(
            username="guard_site", password="x", is_staff=True, is_superuser=True
        )
        self.org = Organization.objects.create(name="Guard Org", owner=self.owner)
        self.org.admins.add(self.admin)
        self.org.staff.add(self.staff)
        self.client = APIClient()
        self.base = f"/api/organizations/{self.org.pk}/"

    def management(self, state: str) -> None:
        DiscordServerManagement.objects.create(organization=self.org, state=state)

    def requests(self) -> list[tuple[str, str, dict[str, Any] | None]]:
        return [
            ("post", "admins/", {"user_id": self.site_admin.pk}),
            ("delete", f"admins/{self.admin.pk}/", None),
            ("post", "staff/", {"user_id": self.site_admin.pk}),
            ("delete", f"staff/{self.staff.pk}/", None),
            ("post", "transfer-ownership/", {"user_id": self.admin.pk}),
        ]

    def test_site_admin_refused_while_enabled_or_revoking(self) -> None:
        for state in ("enabled", "revoking"):
            DiscordServerManagement.objects.filter(organization=self.org).delete()
            self.management(state)
            self.client.force_authenticate(self.site_admin)
            for method, path, payload in self.requests():
                with self.subTest(state=state, path=path):
                    response = getattr(self.client, method)(
                        self.base + path, payload, format="json"
                    )
                    self.assertEqual(response.status_code, 403, response.content)
                    self.assertEqual(response.json()["error"], ROSTER_GUARD_TEXT)
        self.assertFalse(self.org.admins.filter(pk=self.site_admin.pk).exists())
        self.assertFalse(self.org.staff.filter(pk=self.site_admin.pk).exists())
        self.org.refresh_from_db()
        self.assertEqual(self.org.owner, self.owner)

    def test_roster_admin_still_allowed_while_enabled(self) -> None:
        self.management("enabled")
        self.client.force_authenticate(self.admin)
        response = self.client.post(
            self.base + "staff/", {"user_id": self.site_admin.pk}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            self.base + "transfer-ownership/", {"user_id": self.admin.pk}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)

    def test_disabled_keeps_todays_gate(self) -> None:
        self.management("disabled")
        self.client.force_authenticate(self.site_admin)
        response = self.client.post(
            self.base + "admins/", {"user_id": self.site_admin.pk}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(self.org.admins.filter(pk=self.site_admin.pk).exists())

    def test_no_row_keeps_todays_gate(self) -> None:
        self.client.force_authenticate(self.site_admin)
        response = self.client.post(
            self.base + "staff/", {"user_id": self.site_admin.pk}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
