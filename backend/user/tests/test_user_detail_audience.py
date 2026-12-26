from typing import Any

from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.models import CustomUser
from common.internal_api.auth import InternalServiceUser
from org.models import Organization
from tests.cache import flush_run_cache
from tests.populate.utils import ensure_org_user
from user.tests.test_cacheops_integration import _redis_reachable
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
        # Org-staff PATCH still returns the full shape; see #1335.
        self.client.force_authenticate(self.org_staff)
        response = self.client.patch(self._url(self.target.pk), {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("email", response.json())


class UserDetailAudienceCacheTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._redis_ok = _redis_reachable()

    def setUp(self) -> None:
        if not self._redis_ok:
            self.skipTest("Cacheops Redis not reachable")
        flush_run_cache()
        self.target = CustomUser.objects.create_user(
            username="audience_cache_target",
            password="x",
            email="cache_target@example.test",
        )
        self.target.base_profile.nickname = "Original"
        self.target.base_profile.save()
        self.other = CustomUser.objects.create_user(
            username="audience_cache_other", password="x"
        )
        self.staff = CustomUser.objects.create_user(
            username="audience_cache_staff", password="x", is_staff=True
        )
        self.url = f"/api/users/{self.target.pk}/"

    def _get(self, viewer: CustomUser | None) -> dict[str, Any]:
        client = APIClient()
        if viewer is not None:
            client.force_authenticate(viewer)
        response = client.get(self.url)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def _assert_full(self, body: dict[str, Any]) -> None:
        for key in FULL_ONLY_KEYS:
            self.assertIn(key, body)

    def test_staff_primed_then_anonymous_gets_public(self) -> None:
        self._assert_full(self._get(self.staff))
        self.assertEqual(set(self._get(None)), PUBLIC_FIELDS)

    def test_self_primed_then_anonymous_gets_public(self) -> None:
        self._assert_full(self._get(self.target))
        self.assertEqual(set(self._get(None)), PUBLIC_FIELDS)

    def test_self_primed_then_other_signed_in_gets_public(self) -> None:
        self._assert_full(self._get(self.target))
        self.assertEqual(set(self._get(self.other)), PUBLIC_FIELDS)

    def test_anonymous_primed_then_staff_and_self_get_full(self) -> None:
        self.assertEqual(set(self._get(None)), PUBLIC_FIELDS)
        self._assert_full(self._get(self.staff))
        self._assert_full(self._get(self.target))

    def test_public_entry_evicted_by_profile_edit(self) -> None:
        self.assertEqual(self._get(None)["nickname"], "Original")
        client = APIClient()
        client.force_authenticate(self.target)
        response = client.patch(
            "/api/users/me/profile/base/",
            data={"nickname": "Renamed"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self._get(None)["nickname"], "Renamed")

    def test_public_entry_is_served_from_cache(self) -> None:
        first = self._get(None)
        with CaptureQueriesContext(connection) as ctx:
            second = self._get(None)
        self.assertEqual(second, first)
        self.assertEqual(len(ctx), 0)
