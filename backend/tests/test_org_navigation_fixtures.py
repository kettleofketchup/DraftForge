from typing import Any

from django.contrib.auth import get_user
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from org.models import Organization, OrgUser
from org.standing.registry import tracks
from tests.populate.org_navigation import (
    org_navigation_test_data,
    reset_org_navigation_data,
)


@override_settings(
    TEST=True, DEBUG=True, RELEASE=False, NODE_ENV="test", ROOT_URLCONF="tests.urls"
)
class OrgNavigationFixturesTest(TestCase):
    def test_reset_is_idempotent_and_isolated(self) -> None:
        sentinel = Organization.objects.create(name="Unrelated Navigation Sentinel")
        first = reset_org_navigation_data()
        second = reset_org_navigation_data()
        self.assertEqual(first, second)
        self.assertEqual(org_navigation_test_data(), second)
        sentinel.refresh_from_db()
        self.assertEqual(sentinel.name, "Unrelated Navigation Sentinel")
        self.assertEqual(Organization.objects.filter(pk=sentinel.pk).count(), 1)

    def test_navigation_data_has_roles_tracks_and_counts(self) -> None:
        data = reset_org_navigation_data()
        org = Organization.objects.get(pk=data["org"]["pk"])
        admin = CustomUser.objects.get(pk=data["users"]["admin"]["pk"])
        self.assertEqual(org.name, "Navigation Test Org")
        self.assertEqual(org.owner_id, admin.pk)
        self.assertTrue(org.admins.filter(pk=admin.pk).exists())
        self.assertFalse(admin.is_staff)
        self.assertFalse(admin.is_superuser)
        self.assertTrue(org.members_private)
        for role, user in data["users"].items():
            self.assertTrue(user["username"].startswith("nav_"))
            self.assertEqual(
                OrgUser.objects.filter(organization=org, user_id=user["pk"]).exists(),
                role != "outsider",
            )
        self.assertEqual(
            data["tracks"], [{"value": t.key, "label": t.label} for t in tracks()]
        )
        self.assertEqual(data["counts"]["leagues"], 2)
        self.assertEqual(data["counts"]["events"], 2)
        self.assertGreaterEqual(data["counts"]["users"], 2)
        self.assertGreater(data["counts"]["claims_pending"], 0)
        self.assertGreater(data["counts"]["mmr_pending"], 0)

    def test_reset_preserves_existing_login(self) -> None:
        data = reset_org_navigation_data()
        admin = CustomUser.objects.get(pk=data["users"]["admin"]["pk"])
        password_hash = admin.password
        client = APIClient()
        client.force_login(admin)
        reset_org_navigation_data()
        admin.refresh_from_db()
        self.assertEqual(admin.password, password_hash)
        response = client.get("/org-navigation/data/")
        viewer = get_user(response.wsgi_request)
        self.assertTrue(viewer.is_authenticated)
        self.assertEqual(viewer.pk, admin.pk)

    def test_endpoints_are_test_only(self) -> None:
        client = APIClient()
        first = client.post("/org-navigation/reset/").json()
        self.assertEqual(client.get("/org-navigation/data/").json(), first)
        guards: list[dict[str, Any]] = [
            {"TEST": False},
            {"RELEASE": True},
            {"DEBUG": False},
            {"NODE_ENV": "prod"},
        ]
        for guard in guards:
            with self.subTest(guard=guard), override_settings(**guard):
                self.assertEqual(client.get("/org-navigation/data/").status_code, 404)
                self.assertEqual(client.post("/org-navigation/reset/").status_code, 404)
        self.assertEqual(org_navigation_test_data(), first)
