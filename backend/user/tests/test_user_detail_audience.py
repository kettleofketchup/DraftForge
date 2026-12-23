from typing import Any

from django.test import TestCase, override_settings
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.auth import InternalServiceUser
from app.models import CustomUser
from org.models import Organization
from tests.populate.utils import ensure_org_user
from user.tests.test_public_user_list import PUBLIC_FIELDS

FULL_ONLY_KEYS: tuple[str, ...] = (
    "email",
    "is_staff",
    "admin_organization_ids",
    "steam_account_verified",
)


@override_settings(CACHEOPS_ENABLED=False)
class UserDetailAudienceTests(TestCase):
    def setUp(self) -> None:
        self.target = CustomUser.objects.create_user(
            username="audience_target",
            password="x",
            email="target@example.test",
        )
        self.target.steam_account_id = 424242
        self.target.save()
        self.other = CustomUser.objects.create_user(
            username="audience_other", password="x"
        )
        self.staff = CustomUser.objects.create_user(
            username="audience_staff", password="x", is_staff=True
        )
        self.superuser = CustomUser.objects.create_user(
            username="audience_super", password="x", is_superuser=True, is_staff=False
        )
        self.org_admin = CustomUser.objects.create_user(
            username="audience_org_admin", password="x"
        )
        self.org_staff = CustomUser.objects.create_user(
            username="audience_org_staff", password="x"
        )
        self.org = Organization.objects.create(name="Audience Org")
        self.org.admins.add(self.org_admin)
        self.org.staff.add(self.org_staff)
        ensure_org_user(self.target, self.org)
        self.client = APIClient()

    def _url(self, pk: int | str) -> str:
        return f"/api/users/{pk}/"

    def _get(self, viewer: Any, pk: int | str) -> Response:
        if viewer is not None:
            self.client.force_authenticate(viewer)
        return self.client.get(self._url(pk))

    def _assert_public(self, response: Response) -> dict[str, Any]:
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(set(body), PUBLIC_FIELDS)
        return body

    def _assert_full(self, response: Response) -> dict[str, Any]:
        self.assertEqual(response.status_code, 200)
        body = response.json()
        for key in FULL_ONLY_KEYS:
            self.assertIn(key, body)
        return body

    def test_anonymous_is_public(self) -> None:
        self._assert_public(self._get(None, self.target.pk))

    def test_other_signed_in_is_public(self) -> None:
        self._assert_public(self._get(self.other, self.target.pk))

    def test_org_admin_of_shared_org_is_public(self) -> None:
        self._assert_public(self._get(self.org_admin, self.target.pk))

    def test_internal_service_user_is_public(self) -> None:
        body = self._assert_public(self._get(InternalServiceUser(), self.target.pk))
        self.assertIn("discordId", body)

    def test_self_is_full(self) -> None:
        body = self._assert_full(self._get(self.target, self.target.pk))
        self.assertEqual(body["email"], "target@example.test")

    def test_staff_is_full(self) -> None:
        self._assert_full(self._get(self.staff, self.target.pk))

    def test_superuser_without_is_staff_is_full(self) -> None:
        self._assert_full(self._get(self.superuser, self.target.pk))

    def test_self_non_canonical_pk_is_public(self) -> None:
        response = self._get(self.target, f"0{self.target.pk}")
        self.assertIn(response.status_code, (200, 404))
        if response.status_code == 200:
            self.assertEqual(set(response.json()), PUBLIC_FIELDS)
        self.assertNotIn("email", response.json())

    def test_missing_pk_is_404(self) -> None:
        self.assertEqual(self._get(None, 999999).status_code, 404)

    def test_non_digit_pk_is_404(self) -> None:
        for pk in ("abc", "%C2%B2"):
            with self.subTest(pk=pk):
                self.assertEqual(self._get(None, pk).status_code, 404)

    def test_staff_patch_response_is_full(self) -> None:
        self.client.force_authenticate(self.staff)
        response = self.client.patch(
            self._url(self.target.pk), {"nickname": "Renamed"}, format="json"
        )
        self._assert_full(response)

    def test_self_patch_stays_forbidden(self) -> None:
        self.client.force_authenticate(self.target)
        response = self.client.patch(
            self._url(self.target.pk), {"nickname": "Renamed"}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    def test_org_staff_empty_patch_returns_full_shape(self) -> None:
        # Pins open read path (spec T8); follow-up issue flips this.
        self.client.force_authenticate(self.org_staff)
        response = self.client.patch(self._url(self.target.pk), {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("email", response.json())
