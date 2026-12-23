from typing import Any

from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from app.models import CustomUser
from tests.cache import flush_run_cache
from user.models import DotaUserProfile
from user.tests.test_cacheops_integration import _redis_reachable

USERS_URL = "/api/users/"
PUBLIC_FIELDS: set[str] = {
    "pk",
    "username",
    "nickname",
    "discordNickname",
    "avatar",
    "avatarUrl",
    "discordId",
    "steam_account_id",
    "positions",
}


@override_settings(CACHEOPS_ENABLED=False)
class PublicUserListTests(TestCase):
    def setUp(self) -> None:
        self.member = CustomUser.objects.create_user(
            username="public_list_alice", password="x"
        )
        self.staff = CustomUser.objects.create_user(
            username="public_list_bob", password="x", is_staff=True
        )
        self.steam_user = CustomUser.objects.create_user(
            username="public_list_carol", password="x"
        )
        self.steam_user.steam_account_id = 424242
        self.steam_user.save()
        self.client = APIClient()

    def _rows(self) -> list[dict[str, Any]]:
        response = self.client.get(USERS_URL)
        self.assertEqual(response.status_code, 200)
        rows = response.json()
        self.assertIsInstance(rows, list)
        self.assertTrue(rows)
        return rows

    def _assert_public_shape(self) -> None:
        for row in self._rows():
            self.assertEqual(set(row), PUBLIC_FIELDS)

    def test_anonymous_list_is_public_shape(self) -> None:
        self._assert_public_shape()

    def test_authenticated_list_is_public_shape(self) -> None:
        self.client.force_authenticate(self.member)
        self._assert_public_shape()

    def test_staff_list_is_public_shape(self) -> None:
        self.client.force_authenticate(self.staff)
        self._assert_public_shape()

    def test_steam_account_id_serialized(self) -> None:
        row = next(r for r in self._rows() if r["pk"] == self.steam_user.pk)
        self.assertEqual(row["steam_account_id"], 424242)

    def test_list_ordered_by_pk(self) -> None:
        pks = [r["pk"] for r in self._rows()]
        self.assertEqual(pks, sorted(pks))

    def test_row_without_dota_profile_serializes(self) -> None:
        DotaUserProfile.objects.filter(base_profile__user=self.member).delete()
        row = next(r for r in self._rows() if r["pk"] == self.member.pk)
        self.assertIn("positions", row)
        self.assertIsNone(row["positions"])

    def test_anonymous_retrieve_keeps_full_shape(self) -> None:
        response = self.client.get(f"{USERS_URL}{self.staff.pk}/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        for key in (
            "is_staff",
            "is_superuser",
            "is_active",
            "date_joined",
            "admin_organization_ids",
            "steam_account_verified",
        ):
            self.assertIn(key, body)


class PublicListCacheKeyTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._redis_ok = _redis_reachable()

    def setUp(self) -> None:
        if not self._redis_ok:
            self.skipTest("Cacheops Redis not reachable")
        flush_run_cache()
        CustomUser.objects.create_user(username="public_list_dave", password="x")
        self.client = APIClient()

    def test_query_string_shares_cache_entry(self) -> None:
        bare = self.client.get(USERS_URL).json()
        with CaptureQueriesContext(connection) as ctx:
            variant = self.client.get(f"{USERS_URL}?x=1").json()
        self.assertEqual(variant, bare)
        self.assertEqual(len(ctx), 0)
