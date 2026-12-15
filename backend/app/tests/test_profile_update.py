from typing import Any
from unittest.mock import patch

from django.core.cache import cache
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase
from structlog.testing import capture_logs

from app.models import CustomUser
from org.models import Organization
from steam.services import account_lookup
from steam.services.account_lookup import (
    SteamLookupRateLimited,
    cached_exists_key,
    unreachable_key,
)
from tests.populate.utils import ensure_org_user
from user.models import PositionsModel
from user.steam_accounts import mark_steam_account_verified

URL = "/api/profile_update"
ENSURE = "events.eligibility.steam.ensure_steam_account_exists"
LOOKUP_ON = override_settings(
    STEAM_ACCOUNT_LOOKUP_ENABLED=True,
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)


def _make_profile_user(
    username: str, steam_account_id: int | None = None
) -> CustomUser:
    return CustomUser.objects.create(
        username=username,
        positions=PositionsModel.objects.create(),
        steam_account_id=steam_account_id,
    )


@LOOKUP_ON
class ProfileUpdateFriendIdTests(APITestCase):
    def setUp(self) -> None:
        cache.clear()
        self.user = _make_profile_user("pu-user")
        self.staff = _make_profile_user("pu-staff")
        self.org = Organization.objects.create(name="pu-org", owner=self.staff)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def _post(self, steam_account_id: object) -> object:
        return self.client.post(
            URL, {"steam_account_id": steam_account_id}, format="json"
        )

    def _reload(self) -> CustomUser:
        return CustomUser.objects.get(pk=self.user.pk)

    def test_not_found_400_with_code(self) -> None:
        with patch(ENSURE, return_value=False):
            resp = self._post(424242)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "steam_account_not_found")
        self.assertIn("424242", resp.data["error"])
        self.assertIsNone(self._reload().steam_account_id)

    def test_out_of_range_400(self) -> None:
        with patch(ENSURE) as ensure:
            resp = self._post(2**32)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "invalid_friend_id")
        ensure.assert_not_called()
        self.assertIsNone(self._reload().steam_account_id)

    def test_duplicate_409(self) -> None:
        _make_profile_user("pu-other", steam_account_id=515151)
        with patch(ENSURE) as ensure:
            resp = self._post(515151)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(
            resp.data, {"error": "This Friend ID is already linked to another account"}
        )
        ensure.assert_not_called()

    def test_integrity_error_409(self) -> None:
        other = _make_profile_user("pu-racer")

        def claim_first(*_args: object, **_kwargs: object) -> bool:
            CustomUser.objects.filter(pk=other.pk).update(steam_account_id=525252)
            return True

        with (
            patch(ENSURE, side_effect=claim_first),
            patch("user.views_profile.validate_friend_id", return_value=525252),
        ):
            resp = self._post(525252)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(
            resp.data, {"error": "This Friend ID is already linked to another account"}
        )
        self.assertIsNone(self._reload().steam_account_id)

    def test_rate_limited_429(self) -> None:
        with patch(ENSURE, side_effect=SteamLookupRateLimited()):
            resp = self._post(424242)
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp.data["code"], "steam_lookup_rate_limited")
        self.assertIsNone(self._reload().steam_account_id)

    def test_lookup_unavailable_saves_unverified(self) -> None:
        with patch(ENSURE, return_value=None):
            resp = self._post(434343)
        self.assertEqual(resp.status_code, 201)
        user = self._reload()
        self.assertEqual(user.steam_account_id, 434343)
        self.assertFalse(user.steam_account_verified)
        self.assertIsNone(user.steam_account_exists_checked_at)

    def test_confirmed_sets_exists_checked(self) -> None:
        cache.set(cached_exists_key(444444), True)
        with patch(ENSURE, return_value=True):
            resp = self._post(444444)
        self.assertEqual(resp.status_code, 201)
        user = self._reload()
        self.assertEqual(user.steam_account_id, 444444)
        self.assertIsNotNone(user.steam_account_exists_checked_at)
        self.assertFalse(user.steam_account_verified)

    def test_member_cannot_change_verified_id(self) -> None:
        self.user.steam_account_id = 454545
        self.user.save()
        self.assertTrue(mark_steam_account_verified(self.user, self.staff, org_id=None))
        self.client.force_authenticate(self._reload())
        with patch(ENSURE) as ensure:
            resp = self.client.post(
                URL, {"steam_account_id": 464646, "nickname": "nope"}, format="json"
            )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.data["code"], "steam_account_verified_elsewhere")
        self.assertIn("454545", resp.data["error"])
        ensure.assert_not_called()
        user = self._reload()
        self.assertEqual(user.steam_account_id, 454545)
        self.assertNotEqual(user.nickname, "nope")
        self.assertTrue(user.steam_account_verified)

    def _assert_own_verified_id_refused(self, account_id: int) -> None:
        self.client.force_authenticate(self._reload())
        with patch(ENSURE, return_value=True) as ensure:
            resp = self._post(account_id + 1)
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"], "steam_account_verified_elsewhere")
        ensure.assert_not_called()
        user = self._reload()
        self.assertEqual(user.steam_account_id, account_id)
        self.assertTrue(user.steam_account_verified)

    def test_site_staff_member_cannot_change_own_verified_id(self) -> None:
        self.user.steam_account_id = 455455
        self.user.is_staff = True
        self.user.save()
        self.assertTrue(mark_steam_account_verified(self.user, self.staff, org_id=None))
        self._assert_own_verified_id_refused(455455)

    def test_verifying_org_staff_member_cannot_change_own_verified_id(self) -> None:
        org = Organization.objects.create(name="pu-verifier-org")
        org.admins.add(self.user, self.staff)
        ensure_org_user(self.user, org)
        self.user.steam_account_id = 456456
        self.user.save()
        self.assertTrue(
            mark_steam_account_verified(self.user, self.staff, org_id=org.pk)
        )
        self._assert_own_verified_id_refused(456456)

    def test_set_when_empty(self) -> None:
        with patch(ENSURE, return_value=True), capture_logs() as logs:
            resp = self._post(414141)
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.data["steam_account_id"], 414141)
        self.assertEqual(self._reload().steam_account_id, 414141)
        (entry,) = [e for e in logs if e["event"] == "profile_steam_friend_id_changed"]
        self.assertIsNone(entry["old_steam_account_id"])
        self.assertEqual(entry["new_steam_account_id"], 414141)
        self.assertFalse(entry["was_verified"])

    def test_change_when_set(self) -> None:
        self.user.steam_account_id = 404040
        self.user.save()
        self.client.force_authenticate(self._reload())
        with patch(ENSURE, return_value=True):
            resp = self._post(404041)
        self.assertEqual(resp.status_code, 201)
        user = self._reload()
        self.assertEqual(user.steam_account_id, 404041)
        self.assertEqual(user.steamid, 404041 + CustomUser.STEAM_ID_64_BASE)

    def test_change_of_verified_id_refused_without_change_log(self) -> None:
        self.user.steam_account_id = 393939
        self.user.save()
        self.assertTrue(
            mark_steam_account_verified(self.user, self.staff, org_id=self.org.pk)
        )
        self.client.force_authenticate(self._reload())
        with patch(ENSURE, return_value=True), capture_logs() as logs:
            resp = self._post(393940)
        self.assertEqual(resp.status_code, 403, resp.data)
        self.assertEqual(resp.data["code"], "steam_account_verified_elsewhere")
        user = self._reload()
        self.assertEqual(user.steam_account_id, 393939)
        self.assertTrue(user.steam_account_verified)
        self.assertEqual(user.steam_account_verified_org_id, self.org.pk)
        self.assertFalse(
            [e for e in logs if e["event"] == "profile_steam_friend_id_changed"]
        )

    def test_profile_update_same_id_keeps_verification(self) -> None:
        self.user.steam_account_id = 474747
        self.user.save()
        stale = self._reload()
        self.assertTrue(mark_steam_account_verified(self.user, self.staff, org_id=None))
        self.client.force_authenticate(stale)
        with patch(ENSURE) as ensure:
            resp = self.client.post(
                URL, {"steam_account_id": 474747, "nickname": "same"}, format="json"
            )
        self.assertEqual(resp.status_code, 201)
        ensure.assert_not_called()
        user = self._reload()
        self.assertEqual(user.nickname, "same")
        self.assertTrue(user.steam_account_verified)
        self.assertEqual(user.steam_account_verified_by_id, self.staff.pk)

    def test_null_does_not_clear(self) -> None:
        self.user.steam_account_id = 484848
        self.user.save()
        self.client.force_authenticate(self._reload())
        with patch(ENSURE) as ensure, capture_logs() as logs:
            resp = self._post(None)
        self.assertEqual(resp.status_code, 201)
        ensure.assert_not_called()
        self.assertEqual(self._reload().steam_account_id, 484848)
        self.assertFalse(
            [e for e in logs if e["event"] == "profile_steam_friend_id_changed"]
        )


@LOOKUP_ON
class ProfileUpdateFriendIdRecheckTests(APITestCase):
    def setUp(self) -> None:
        cache.clear()
        self.user = _make_profile_user("pu-recheck", steam_account_id=707070)
        self.client = APIClient()

    def _set(self, **fields: object) -> None:
        for name, value in fields.items():
            setattr(self.user, name, value)
        self.user.save()
        self.client.force_authenticate(self._reload())

    def _flag(self) -> None:
        self._set(steam_account_not_found_at=timezone.now())

    def _post(self, steam_account_id: object, nickname: str = "renamed") -> Any:
        return self.client.post(
            URL,
            {"steam_account_id": steam_account_id, "nickname": nickname},
            format="json",
        )

    def _reload(self) -> CustomUser:
        return CustomUser.objects.nocache().get(pk=self.user.pk)

    def test_new_id_clears_not_found(self) -> None:
        self._flag()
        cache.set(cached_exists_key(717171), True)
        with patch(ENSURE, return_value=True):
            resp = self._post(717171)
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertFalse(resp.data["steam_account_not_found"])
        user = self._reload()
        self.assertEqual(user.steam_account_id, 717171)
        self.assertIsNone(user.steam_account_not_found_at)
        self.assertIsNotNone(user.steam_account_exists_checked_at)

    def test_new_id_unreachable_stamps_lookup_failed(self) -> None:
        self._flag()
        cache.set(unreachable_key(727272), True)
        with patch(ENSURE, return_value=None):
            resp = self._post(727272)
        self.assertEqual(resp.status_code, 201, resp.data)
        user = self._reload()
        self.assertEqual(user.steam_account_id, 727272)
        self.assertIsNone(user.steam_account_not_found_at)
        self.assertIsNotNone(user.steam_account_lookup_failed_at)
        self.assertIsNone(user.steam_account_exists_checked_at)
        self.assertTrue(user.steam_account_unconfirmed)

    def test_flagged_same_id_exists_clears_flag(self) -> None:
        self._flag()
        with patch(ENSURE, return_value=True) as ensure:
            resp = self._post(707070)
        self.assertEqual(resp.status_code, 201, resp.data)
        ensure.assert_called_once()
        self.assertTrue(ensure.call_args.kwargs["fresh"])
        self.assertTrue(ensure.call_args.kwargs["charge_budget"])
        self.assertFalse(resp.data["steam_account_not_found"])
        user = self._reload()
        self.assertEqual(user.nickname, "renamed")
        self.assertIsNone(user.steam_account_not_found_at)
        self.assertIsNotNone(user.steam_account_exists_checked_at)

    def test_flagged_same_id_missing_400(self) -> None:
        self._flag()
        with patch(ENSURE, return_value=False):
            resp = self._post(707070)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["code"], "steam_account_not_found")
        self.assertIn("707070", resp.data["error"])
        user = self._reload()
        self.assertNotEqual(user.nickname, "renamed")
        self.assertIsNotNone(user.steam_account_not_found_at)

    def test_flagged_same_id_rate_limited_429(self) -> None:
        self._flag()
        with patch(ENSURE, side_effect=SteamLookupRateLimited()):
            resp = self._post(707070)
        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp.data["code"], "steam_lookup_rate_limited")
        user = self._reload()
        self.assertNotEqual(user.nickname, "renamed")
        self.assertIsNotNone(user.steam_account_not_found_at)

    def test_flagged_same_id_unreachable_503(self) -> None:
        self._flag()
        with patch(ENSURE, return_value=None):
            resp = self._post(707070)
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.data["code"], "steam_unreachable_recheck")
        self.assertIn("707070", resp.data["error"])
        user = self._reload()
        self.assertNotEqual(user.nickname, "renamed")
        self.assertIsNotNone(user.steam_account_not_found_at)
        self.assertIsNone(user.steam_account_lookup_failed_at)

    def test_unflagged_unconfirmed_same_id_no_lookup(self) -> None:
        self._set(steam_account_lookup_failed_at=timezone.now())
        with patch(ENSURE) as ensure:
            resp = self._post(707070)
        self.assertEqual(resp.status_code, 201, resp.data)
        ensure.assert_not_called()
        user = self._reload()
        self.assertEqual(user.nickname, "renamed")
        self.assertIsNotNone(user.steam_account_lookup_failed_at)

    def test_confirmed_same_id_no_lookup(self) -> None:
        self._set(steam_account_exists_checked_at=timezone.now())
        with patch(ENSURE) as ensure:
            resp = self._post(707070)
        self.assertEqual(resp.status_code, 201, resp.data)
        ensure.assert_not_called()
        self.assertEqual(self._reload().nickname, "renamed")


EXISTS: dict[str, Any] = {"response": {"players": [{"steamid": "x"}]}}


@LOOKUP_ON
class ProfileUpdateFriendIdTransportTest(TransactionTestCase):
    def setUp(self) -> None:
        cache.clear()
        self.user = _make_profile_user("pu-transport", steam_account_id=737373)
        self.client_api = APIClient()
        log_patcher = patch.object(account_lookup, "log")
        self.lookup_log = log_patcher.start()
        self.addCleanup(log_patcher.stop)
        fetch_patcher = patch.object(account_lookup, "_fetch", return_value=EXISTS)
        self.fetch = fetch_patcher.start()
        self.addCleanup(fetch_patcher.stop)

    def _post(self, body: dict[str, object]) -> Any:
        self.client_api.force_authenticate(
            CustomUser.objects.nocache().get(pk=self.user.pk)
        )
        return self.client_api.post(URL, body, format="json")

    def _reload(self) -> CustomUser:
        return CustomUser.objects.nocache().get(pk=self.user.pk)

    def test_flagged_resave_fetches_once_outside_atomic(self) -> None:
        self.user.steam_account_not_found_at = timezone.now()
        self.user.save()
        resp = self._post({"steam_account_id": 737373})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.fetch.assert_called_once()
        logged = [c.args[0] for c in self.lookup_log.error.call_args_list]
        self.assertNotIn("steam_account_lookup_in_atomic", logged)
        user = self._reload()
        self.assertIsNone(user.steam_account_not_found_at)
        self.assertIsNotNone(user.steam_account_exists_checked_at)

    def test_new_id_global_budget_exhausted_stamps_lookup_failed(self) -> None:
        with patch.object(account_lookup, "GLOBAL_LOOKUP_LIMIT", 0):
            resp = self._post({"steam_account_id": 737374})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(self.fetch.call_count, 0)
        user = self._reload()
        self.assertEqual(user.steam_account_id, 737374)
        self.assertIsNotNone(user.steam_account_lookup_failed_at)
        self.assertTrue(user.steam_account_unconfirmed)

    def test_nickname_only_with_unchanged_id_no_fetch(self) -> None:
        resp = self._post({"steam_account_id": 737373, "nickname": "nick"})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(self.fetch.call_count, 0)
        self.assertEqual(self._reload().nickname, "nick")

    def test_unconfirmed_unchanged_id_no_fetch(self) -> None:
        self.user.steam_account_lookup_failed_at = timezone.now()
        self.user.save()
        resp = self._post({"steam_account_id": 737373, "nickname": "nick2"})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(self.fetch.call_count, 0)
        self.assertEqual(self._reload().nickname, "nick2")


@LOOKUP_ON
class ProfileUpdateLookupOutsideAtomicTest(TransactionTestCase):
    def setUp(self) -> None:
        cache.clear()

    def test_lookup_runs_outside_atomic(self) -> None:
        user = _make_profile_user("pu-atomic")
        client = APIClient()
        client.force_authenticate(user)
        seen: list[bool] = []

        def ensure(*_args: object, **_kwargs: object) -> bool:
            seen.append(connection.in_atomic_block)
            return True

        with patch(ENSURE, side_effect=ensure):
            resp = client.post(URL, {"steam_account_id": 494949}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(seen, [False])
        self.assertEqual(CustomUser.objects.get(pk=user.pk).steam_account_id, 494949)
