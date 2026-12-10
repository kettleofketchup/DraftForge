from datetime import timedelta
from typing import Any

from django.core.cache import cache
from django.test import TransactionTestCase, override_settings
from django.urls import include, path
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from backend import urls as backend_urls
from events.constants import EventState
from events.models import Event, EventSignup
from league.models import League
from org.models import Organization
from steam.services.account_lookup import (
    cached_exists_key,
    stub_key,
    unreachable_key,
    user_budget_key,
)
from tests.populate.constants import (
    STEAM_FRIEND_ID_CHECK_EVENT_NAME,
    STEAM_FRIEND_ID_CHECK_FLAGGED_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_FLAGGED_PK,
    STEAM_FRIEND_ID_CHECK_FLAGGED_USERNAME,
    STEAM_FRIEND_ID_CHECK_LEGACY_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_LEGACY_PK,
    STEAM_FRIEND_ID_CHECK_LEGACY_USERNAME,
    STEAM_FRIEND_ID_CHECK_NO_ID_PK,
    STEAM_FRIEND_ID_CHECK_NO_ID_REPLACEMENT_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_NO_ID_USERNAME,
    STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_UNCHECKED_PK,
    STEAM_FRIEND_ID_CHECK_UNCHECKED_REPLACEMENT_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_UNCHECKED_USERNAME,
    STEAM_FRIEND_ID_CHECK_UNREACHABLE_FRIEND_ID,
    STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK,
    STEAM_FRIEND_ID_CHECK_UNREACHABLE_USERNAME,
)
from tests.populate.utils import ensure_league_user, ensure_org_user
from user.models import PositionsModel

STUB_URL = "/api/tests/steam-lookup-stub/"
RESET_URL = "/api/tests/steam-friend-id-check/reset/"
LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
TEST_ENV = {"TEST": True, "DEBUG": True, "RELEASE": False, "NODE_ENV": "test"}
ACCOUNT_ID = 939924399

urlpatterns = [
    path("api/tests/", include("tests.urls")),
    *backend_urls.urlpatterns,
]

USERS: list[tuple[int, str, int | None]] = [
    (
        STEAM_FRIEND_ID_CHECK_UNCHECKED_PK,
        STEAM_FRIEND_ID_CHECK_UNCHECKED_USERNAME,
        STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID,
    ),
    (STEAM_FRIEND_ID_CHECK_NO_ID_PK, STEAM_FRIEND_ID_CHECK_NO_ID_USERNAME, None),
    (
        STEAM_FRIEND_ID_CHECK_FLAGGED_PK,
        STEAM_FRIEND_ID_CHECK_FLAGGED_USERNAME,
        STEAM_FRIEND_ID_CHECK_FLAGGED_FRIEND_ID,
    ),
    (
        STEAM_FRIEND_ID_CHECK_LEGACY_PK,
        STEAM_FRIEND_ID_CHECK_LEGACY_USERNAME,
        STEAM_FRIEND_ID_CHECK_LEGACY_FRIEND_ID,
    ),
    (
        STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK,
        STEAM_FRIEND_ID_CHECK_UNREACHABLE_USERNAME,
        STEAM_FRIEND_ID_CHECK_UNREACHABLE_FRIEND_ID,
    ),
]


@override_settings(CACHES=LOCMEM, ROOT_URLCONF=__name__, **TEST_ENV)
class SteamLookupStubEndpointTests(TransactionTestCase):
    def setUp(self) -> None:
        cache.clear()
        self.client = APIClient()

    def post(self, body: dict[str, Any]) -> Any:
        return self.client.post(STUB_URL, body, format="json")

    def test_sets_stub_and_clears_lookup_keys(self) -> None:
        cache.set(cached_exists_key(ACCOUNT_ID), False, 60)
        cache.set(unreachable_key(ACCOUNT_ID), True, 60)
        cache.set(user_budget_key(77), 9, 60)
        response = self.post({"account_id": ACCOUNT_ID, "result": "missing"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {"ok": True})
        self.assertEqual(cache.get(stub_key(ACCOUNT_ID)), "missing")
        self.assertIsNone(cache.get(cached_exists_key(ACCOUNT_ID)))
        self.assertIsNone(cache.get(unreachable_key(ACCOUNT_ID)))
        self.assertEqual(cache.get(user_budget_key(77)), 9)

    def test_null_deletes_stub(self) -> None:
        cache.set(stub_key(ACCOUNT_ID), "exists", 60)
        cache.set(cached_exists_key(ACCOUNT_ID), True, 60)
        response = self.post({"account_id": ACCOUNT_ID, "result": None})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(cache.get(stub_key(ACCOUNT_ID)))
        self.assertIsNone(cache.get(cached_exists_key(ACCOUNT_ID)))

    def test_reset_budget_user_id_deletes_budget(self) -> None:
        cache.set(user_budget_key(77), 9, 60)
        response = self.post(
            {"account_id": ACCOUNT_ID, "result": "exists", "reset_budget_user_id": 77}
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(cache.get(user_budget_key(77)))

    def test_rejects_bad_body(self) -> None:
        for body in (
            {"account_id": ACCOUNT_ID, "result": "maybe"},
            {"account_id": ACCOUNT_ID},
            {"account_id": "12", "result": "exists"},
            {"account_id": ACCOUNT_ID, "result": "exists", "extra": 1},
        ):
            with self.subTest(body=body):
                self.assertEqual(self.post(body).status_code, 400)
        self.assertIsNone(cache.get(stub_key(ACCOUNT_ID)))

    @override_settings(TEST=False)
    def test_404_outside_test_environment(self) -> None:
        response = self.post({"account_id": ACCOUNT_ID, "result": "exists"})
        self.assertEqual(response.status_code, 404)
        self.assertIsNone(cache.get(stub_key(ACCOUNT_ID)))


@override_settings(CACHES=LOCMEM, ROOT_URLCONF=__name__, **TEST_ENV)
class SteamFriendIdCheckResetTests(TransactionTestCase):
    def setUp(self) -> None:
        cache.clear()
        self.client = APIClient()
        owner = CustomUser.objects.create_user(username="fid_check_owner")
        self.org = Organization.objects.create(name="Fid Check Org", owner=owner)
        self.league = League.objects.create(
            name="Fid Check League", organization=self.org, steam_league_id=88888
        )
        self.event = Event.objects.create(
            organization=self.org,
            name=STEAM_FRIEND_ID_CHECK_EVENT_NAME,
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            created_by=owner,
            require_steam_id=True,
            auto_approve=True,
        )
        self.users: dict[int, CustomUser] = {}
        for pk, username, friend_id in USERS:
            user = CustomUser(
                pk=pk,
                username=username,
                nickname=username,
                positions=PositionsModel.objects.create(),
                steam_account_id=friend_id,
                has_active_dota_mmr=True,
            )
            user.set_unusable_password()
            user.save()
            org_user = ensure_org_user(user, self.org, mmr=3000)
            ensure_league_user(user, org_user, self.league)
            self.users[pk] = user

    def reset(self, pk: int) -> Any:
        return self.client.post(RESET_URL, {"user_pk": pk}, format="json")

    def mutate(self, user: CustomUser, new_id: int | None) -> None:
        now = timezone.now()
        user.steam_account_id = new_id
        user.steam_account_exists_checked_at = now
        user.steam_account_not_found_at = now
        user.steam_account_lookup_failed_at = now
        user.save()

    def assert_restored(
        self, pk: int, friend_id: int | None, *, not_found: bool, signed_up: bool
    ) -> None:
        user = CustomUser.objects.get(pk=pk)
        self.assertEqual(user.steam_account_id, friend_id)
        self.assertIsNone(user.steam_account_exists_checked_at)
        self.assertIsNone(user.steam_account_lookup_failed_at)
        self.assertIsNone(user.steam_account_verified_at)
        self.assertEqual(user.steam_account_not_found_at is not None, not_found)
        self.assertEqual(
            EventSignup.objects.filter(event=self.event, user_id=pk).exists(),
            signed_up,
        )

    def seed_keys(self, pk: int, account_ids: list[int]) -> None:
        cache.set(user_budget_key(pk), 9, 60)
        for account_id in account_ids:
            cache.set(stub_key(account_id), "exists", 60)
            cache.set(cached_exists_key(account_id), True, 60)
            cache.set(unreachable_key(account_id), True, 60)

    def assert_keys_cleared(self, pk: int, account_ids: list[int]) -> None:
        self.assertIsNone(cache.get(user_budget_key(pk)))
        for account_id in account_ids:
            self.assertIsNone(cache.get(stub_key(account_id)))
            self.assertIsNone(cache.get(cached_exists_key(account_id)))
            self.assertIsNone(cache.get(unreachable_key(account_id)))

    def test_unchecked_user_restored_after_replacement(self) -> None:
        pk = STEAM_FRIEND_ID_CHECK_UNCHECKED_PK
        replacement = STEAM_FRIEND_ID_CHECK_UNCHECKED_REPLACEMENT_FRIEND_ID
        self.mutate(self.users[pk], replacement)
        EventSignup.objects.create(event=self.event, user=self.users[pk])
        ids = [STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID, replacement]
        self.seed_keys(pk, ids)
        response = self.reset(pk)
        self.assertEqual(response.status_code, 200, response.content)
        self.assert_restored(
            pk,
            STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID,
            not_found=False,
            signed_up=False,
        )
        self.assertEqual(
            CustomUser.objects.get(pk=pk).steamid,
            STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID + CustomUser.STEAM_ID_64_BASE,
        )
        self.assert_keys_cleared(pk, ids)

    def test_no_id_user_cleared(self) -> None:
        pk = STEAM_FRIEND_ID_CHECK_NO_ID_PK
        replacement = STEAM_FRIEND_ID_CHECK_NO_ID_REPLACEMENT_FRIEND_ID
        self.mutate(self.users[pk], replacement)
        self.seed_keys(pk, [replacement])
        self.assertEqual(self.reset(pk).status_code, 200)
        self.assert_restored(pk, None, not_found=False, signed_up=False)
        self.assertIsNone(CustomUser.objects.get(pk=pk).steamid)
        self.assert_keys_cleared(pk, [replacement])

    def test_flagged_user_keeps_not_found(self) -> None:
        pk = STEAM_FRIEND_ID_CHECK_FLAGGED_PK
        user = self.users[pk]
        user.steam_account_exists_checked_at = timezone.now()
        user.save()
        self.assertEqual(self.reset(pk).status_code, 200)
        self.assert_restored(
            pk,
            STEAM_FRIEND_ID_CHECK_FLAGGED_FRIEND_ID,
            not_found=True,
            signed_up=False,
        )
        self.assertTrue(CustomUser.objects.get(pk=pk).steam_account_not_found)

    def test_legacy_signup_recreated_and_kept(self) -> None:
        pk = STEAM_FRIEND_ID_CHECK_LEGACY_PK
        self.mutate(self.users[pk], 939924398)
        self.assertEqual(self.reset(pk).status_code, 200)
        self.assert_restored(
            pk,
            STEAM_FRIEND_ID_CHECK_LEGACY_FRIEND_ID,
            not_found=False,
            signed_up=True,
        )
        signup = EventSignup.objects.get(event=self.event, user_id=pk)
        self.assertTrue(signup.self_made)
        self.assertEqual(self.reset(pk).status_code, 200)
        self.assertEqual(
            EventSignup.objects.get(event=self.event, user_id=pk).pk, signup.pk
        )

    def test_unreachable_user_restored(self) -> None:
        pk = STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK
        self.mutate(self.users[pk], STEAM_FRIEND_ID_CHECK_UNREACHABLE_FRIEND_ID)
        EventSignup.objects.create(event=self.event, user=self.users[pk])
        self.assertEqual(self.reset(pk).status_code, 200)
        self.assert_restored(
            pk,
            STEAM_FRIEND_ID_CHECK_UNREACHABLE_FRIEND_ID,
            not_found=False,
            signed_up=False,
        )

    def test_rejects_other_pks(self) -> None:
        other = CustomUser.objects.create_user(username="not_a_check_user")
        for pk in (other.pk, 5101, 5116):
            with self.subTest(pk=pk):
                self.assertEqual(self.reset(pk).status_code, 400)
        self.assertEqual(
            self.client.post(RESET_URL, {}, format="json").status_code, 400
        )

    def test_missing_user_conflict(self) -> None:
        pk = STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK
        self.users[pk].delete()
        self.assertEqual(self.reset(pk).status_code, 409)

    @override_settings(TEST=False)
    def test_404_outside_test_environment(self) -> None:
        pk = STEAM_FRIEND_ID_CHECK_UNCHECKED_PK
        self.mutate(self.users[pk], 939924397)
        self.assertEqual(self.reset(pk).status_code, 404)
        self.assertEqual(CustomUser.objects.get(pk=pk).steam_account_id, 939924397)
