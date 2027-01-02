from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import requests
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser, GameType
from events.eligibility.steam import (
    UNCONFIRMED_NOTICE,
    FriendIdCheck,
    check_signup_friend_id,
    event_requires_friend_id,
    friend_id_error_status,
    friend_id_replaceable,
    recheck_stored_friend_id,
    record_friend_id_lookup,
    unconfirmed_notice,
)
from events.models import Event, EventState
from events.tests.base import EventTestCase
from org.models import Organization
from steam.services import account_lookup
from steam.services.account_lookup import (
    USER_LOOKUP_LIMIT,
    SteamLookupRateLimited,
    cached_exists_key,
    unreachable_key,
    user_budget_key,
)

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
LOOKUP_ON = override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True, CACHES=LOCMEM)
ENSURE = "events.eligibility.steam.ensure_steam_account_exists"
OUTCOMES = (
    "steam_account_exists_checked_at",
    "steam_account_not_found_at",
    "steam_account_lookup_failed_at",
)
EXISTS: dict[str, Any] = {"response": {"players": [{"steamid": "x"}]}}
MISSING: dict[str, Any] = {"response": {"players": []}}


def stored_not_found(account_id: int) -> str:
    return (
        f"Steam has no account with Friend ID {account_id}. Check the number on "
        "your Dota 2 profile or Steam friends page and enter it again. Entering "
        "the same number checks it again."
    )


class _Helpers:
    def outcomes(self, user: CustomUser) -> dict[str, object]:
        row = CustomUser.objects.nocache().filter(pk=user.pk).values(*OUTCOMES).get()
        return row

    def stored(self, user: CustomUser, account_id: int, **fields: object) -> None:
        user.steam_account_id = account_id
        for name, value in fields.items():
            setattr(user, name, value)
        user.save()


@LOOKUP_ON
class CheckSignupFriendIdTests(_Helpers, EventTestCase):
    def setUp(self) -> None:
        cache.clear()
        self.required = self.make_event(require_steam_id=True)
        self.unrelated = self.make_event()

    def user_with(self, account_id: int, **fields: object) -> CustomUser:
        user = self.make_user()
        self.stored(user, account_id, **fields)
        return user

    def flagged(self, account_id: int) -> CustomUser:
        return self.user_with(account_id, steam_account_not_found_at=timezone.now())

    def test_stored_unchecked_exists_confirms_and_stamps(self) -> None:
        user = self.user_with(810001)
        with patch(ENSURE, return_value=True) as ensure:
            result = check_signup_friend_id(None, user, self.required)
        self.assertIs(result, FriendIdCheck.CONFIRMED)
        ensure.assert_called_once_with(
            810001, budget_user=user, fresh=False, charge_budget=False
        )
        row = self.outcomes(user)
        self.assertIsNotNone(row["steam_account_exists_checked_at"])
        self.assertIsNone(row["steam_account_not_found_at"])
        self.assertIsNone(row["steam_account_lookup_failed_at"])

    def test_stored_unchecked_missing_raises_and_flags(self) -> None:
        user = self.user_with(810002, steam_account_lookup_failed_at=timezone.now())
        with patch(ENSURE, return_value=False):
            with self.assertRaises(DjangoValidationError) as cm:
                check_signup_friend_id("", user, self.required)
        self.assertEqual(cm.exception.code, "steam_account_not_found")
        self.assertEqual(cm.exception.messages[0], stored_not_found(810002))
        row = self.outcomes(user)
        self.assertIsNotNone(row["steam_account_not_found_at"])
        self.assertIsNone(row["steam_account_exists_checked_at"])
        self.assertIsNone(row["steam_account_lookup_failed_at"])
        self.assertTrue(friend_id_replaceable(user))

    def test_stored_unchecked_unreachable_unconfirmed(self) -> None:
        user = self.user_with(810003)
        with patch(ENSURE, return_value=None):
            result = check_signup_friend_id(None, user, self.required)
        self.assertIs(result, FriendIdCheck.UNCONFIRMED)
        self.assertIsNotNone(self.outcomes(user)["steam_account_lookup_failed_at"])
        user.refresh_from_db()
        self.assertTrue(user.steam_account_unconfirmed)
        self.assertEqual(
            unconfirmed_notice(user),
            "Steam couldn't be reached to confirm your Friend ID 810003. "
            "You're signed up; organizers will see it as unconfirmed.",
        )

    def test_unconfirmed_always_writes_lookup_failed_at(self) -> None:
        live = self.user_with(810004)
        with patch(ENSURE, return_value=None):
            self.assertIs(
                check_signup_friend_id(None, live, self.required),
                FriendIdCheck.UNCONFIRMED,
            )
        offline = self.user_with(810005)
        cache.set(unreachable_key(810005), True)
        with patch(ENSURE) as ensure:
            self.assertIs(
                check_signup_friend_id(None, offline, self.required, network=False),
                FriendIdCheck.UNCONFIRMED,
            )
        ensure.assert_not_called()
        for user in (live, offline):
            with self.subTest(user=user.steam_account_id):
                user.refresh_from_db()
                self.assertTrue(user.steam_account_unconfirmed)

    def test_flagged_refused_without_lookup(self) -> None:
        cases: tuple[dict[str, Any], ...] = (
            {"return_value": None},
            {"side_effect": SteamLookupRateLimited},
        )
        for offset, kwargs in enumerate(cases):
            with self.subTest(case=offset):
                user = self.flagged(810010 + offset)
                with patch(ENSURE, **kwargs) as ensure:
                    with self.assertRaises(DjangoValidationError) as cm:
                        check_signup_friend_id(None, user, self.required)
                ensure.assert_not_called()
                self.assertEqual(cm.exception.code, "steam_account_not_found")
                self.assertEqual(
                    cm.exception.messages[0], stored_not_found(user.steam_account_id)
                )
                self.assertIsNotNone(self.outcomes(user)["steam_account_not_found_at"])

    def test_confirmed_and_verified_skip_lookup(self) -> None:
        checked = self.user_with(810020, steam_account_exists_checked_at=timezone.now())
        verified = self.user_with(
            810021,
            steam_account_verified_at=timezone.now(),
            steam_account_verified_by=self.admin,
        )
        with patch(ENSURE) as ensure:
            for user in (checked, verified):
                for fid in (None, str(user.steam_account_id)):
                    with self.subTest(user=user.steam_account_id, fid=fid):
                        self.assertIs(
                            check_signup_friend_id(fid, user, self.required),
                            FriendIdCheck.CONFIRMED,
                        )
        ensure.assert_not_called()

    def test_verified_with_not_found_at_not_flagged(self) -> None:
        user = self.user_with(
            810022,
            steam_account_verified_at=timezone.now(),
            steam_account_verified_by=self.admin,
            steam_account_not_found_at=timezone.now(),
        )
        self.assertFalse(user.steam_account_not_found)
        self.assertFalse(friend_id_replaceable(user))
        with patch(ENSURE) as ensure:
            self.assertIs(
                check_signup_friend_id(None, user, self.required),
                FriendIdCheck.CONFIRMED,
            )
        ensure.assert_not_called()

    def test_event_without_requirement_skips(self) -> None:
        self.assertFalse(event_requires_friend_id(self.unrelated))
        flagged = self.flagged(810030)
        unchecked = self.user_with(810031)
        with patch(ENSURE) as ensure:
            for user in (flagged, unchecked):
                with self.subTest(user=user.steam_account_id):
                    self.assertIs(
                        check_signup_friend_id(None, user, self.unrelated),
                        FriendIdCheck.SKIPPED,
                    )
        ensure.assert_not_called()
        newcomer = self.make_user()
        cache.set(unreachable_key(810032), True)
        with patch(ENSURE, return_value=None) as ensure:
            self.assertIs(
                check_signup_friend_id("810032", newcomer, self.unrelated),
                FriendIdCheck.SKIPPED,
            )
        ensure.assert_called_once_with(810032, budget_user=newcomer)

    def test_reentered_flagged_id_never_blocks_unrelated_event(self) -> None:
        user = self.flagged(810033)
        for kwargs in (
            {"return_value": False},
            {"return_value": None},
            {"side_effect": SteamLookupRateLimited},
        ):
            with self.subTest(**{k: str(v) for k, v in kwargs.items()}):
                with patch(ENSURE, **kwargs):
                    self.assertIs(
                        check_signup_friend_id("810033", user, self.unrelated),
                        FriendIdCheck.SKIPPED,
                    )
        self.assertIsNotNone(self.outcomes(user)["steam_account_not_found_at"])

    def test_require_profile_complete_only_checks(self) -> None:
        event = self.make_event(require_profile_complete=True)
        self.assertTrue(event_requires_friend_id(event))
        user = self.user_with(810040)
        with patch(ENSURE, return_value=True) as ensure:
            self.assertIs(
                check_signup_friend_id(None, user, event), FriendIdCheck.CONFIRMED
            )
        ensure.assert_called_once()

    @override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=False)
    def test_lookups_disabled_skipped_nothing_written(self) -> None:
        user = self.user_with(810050)
        newcomer = self.make_user()
        with patch.object(account_lookup, "_fetch") as fetch:
            for fid in (None, "810050"):
                with self.subTest(fid=fid):
                    self.assertIs(
                        check_signup_friend_id(fid, user, self.required),
                        FriendIdCheck.SKIPPED,
                    )
            self.assertIs(
                check_signup_friend_id("810051", newcomer, self.required),
                FriendIdCheck.SKIPPED,
            )
        self.assertEqual(fetch.call_count, 0)
        for person in (user, newcomer):
            self.assertEqual(self.outcomes(person), dict.fromkeys(OUTCOMES))

    def test_same_flagged_id_reentered_rate_limited_raises(self) -> None:
        user = self.flagged(810060)
        with patch(ENSURE, side_effect=SteamLookupRateLimited) as ensure:
            with self.assertRaises(DjangoValidationError) as cm:
                check_signup_friend_id(" 810060 ", user, self.required)
        ensure.assert_called_once_with(
            810060, budget_user=user, fresh=True, charge_budget=True
        )
        self.assertEqual(cm.exception.code, "steam_lookup_rate_limited")
        self.assertEqual(friend_id_error_status(cm.exception.code), 429)
        self.assertIsNotNone(self.outcomes(user)["steam_account_not_found_at"])

    def test_same_flagged_id_reentered_unreachable_refused(self) -> None:
        user = self.flagged(810061)
        with patch(ENSURE, return_value=None):
            with self.assertRaises(DjangoValidationError) as cm:
                check_signup_friend_id("810061", user, self.required)
        self.assertEqual(cm.exception.code, "steam_unreachable_recheck")
        self.assertEqual(
            cm.exception.messages[0],
            "Steam couldn't be reached to re-check Friend ID 810061. Try again "
            "in a few minutes or enter a different number.",
        )
        self.assertEqual(friend_id_error_status(cm.exception.code), 503)
        row = self.outcomes(user)
        self.assertIsNotNone(row["steam_account_not_found_at"])
        self.assertIsNone(row["steam_account_lookup_failed_at"])

    def test_same_flagged_id_reentered_found_clears_flag(self) -> None:
        user = self.flagged(810062)
        with patch(ENSURE, return_value=True):
            self.assertIs(
                check_signup_friend_id("810062", user, self.required),
                FriendIdCheck.CONFIRMED,
            )
        row = self.outcomes(user)
        self.assertIsNone(row["steam_account_not_found_at"])
        self.assertIsNotNone(row["steam_account_exists_checked_at"])

    def test_same_unflagged_id_reentered_unreachable_unconfirmed(self) -> None:
        user = self.user_with(810063)
        with patch(ENSURE, return_value=None) as ensure:
            self.assertIs(
                check_signup_friend_id("810063", user, self.required),
                FriendIdCheck.UNCONFIRMED,
            )
        ensure.assert_called_once_with(
            810063, budget_user=user, fresh=True, charge_budget=True
        )
        self.assertIsNotNone(self.outcomes(user)["steam_account_lookup_failed_at"])

    def test_new_id_while_flagged_allowed(self) -> None:
        user = self.flagged(810070)
        cache.set(cached_exists_key(810071), True)
        with patch(ENSURE, return_value=True) as ensure:
            self.assertIs(
                check_signup_friend_id("810071", user, self.required),
                FriendIdCheck.CONFIRMED,
            )
        ensure.assert_called_once_with(810071, budget_user=user)
        with patch(ENSURE, return_value=False):
            with self.assertRaises(DjangoValidationError) as cm:
                check_signup_friend_id("810072", user, self.required)
        self.assertEqual(cm.exception.code, "steam_account_not_found")
        cache.set(unreachable_key(810073), True)
        with patch(ENSURE, return_value=None):
            self.assertIs(
                check_signup_friend_id("810073", user, self.required),
                FriendIdCheck.UNCONFIRMED,
            )

    def test_new_id_while_not_flagged_already_set_copy(self) -> None:
        unchecked = self.user_with(810080)
        site = self.user_with(
            810081,
            steam_account_verified_at=timezone.now(),
            steam_account_verified_by=self.admin,
        )
        by_org = self.user_with(
            810082,
            steam_account_verified_at=timezone.now(),
            steam_account_verified_by=self.admin,
            steam_account_verified_org=self.org,
        )
        cases = (
            (
                unchecked,
                "Your Friend ID is already set to 810080; change it from your profile.",
            ),
            (
                site,
                "Your Friend ID 810081 was verified by site staff; contact them "
                "to change it.",
            ),
            (
                by_org,
                f"Your Friend ID 810082 was verified by {self.org.name}; contact "
                "them to change it.",
            ),
        )
        with patch(ENSURE) as ensure:
            for user, message in cases:
                with self.subTest(user=user.steam_account_id):
                    with self.assertRaises(DjangoValidationError) as cm:
                        check_signup_friend_id("810089", user, self.required)
                    self.assertEqual(cm.exception.code, "friend_id_already_set")
                    self.assertEqual(cm.exception.messages[0], message)
        ensure.assert_not_called()

    def test_record_race_guard(self) -> None:
        user = self.user_with(810090)
        other = CustomUser.objects.nocache().get(pk=user.pk)
        other.steam_account_id = 810091
        other.save()
        for exists in (True, False, None):
            with self.subTest(exists=exists):
                user.steam_account_id = 810090
                record_friend_id_lookup(user, exists)
                self.assertEqual(user.steam_account_id, 810091)
                self.assertEqual(self.outcomes(user), dict.fromkeys(OUTCOMES))

    def test_record_none_keeps_not_found_flag(self) -> None:
        user = self.flagged(810092)
        record_friend_id_lookup(user, None)
        row = self.outcomes(user)
        self.assertIsNotNone(row["steam_account_not_found_at"])
        self.assertIsNone(row["steam_account_lookup_failed_at"])

    def test_steam64_and_whitespace_input(self) -> None:
        user = self.make_user()
        with patch(ENSURE) as ensure:
            with self.assertRaises(DjangoValidationError) as cm:
                check_signup_friend_id(" 76561198000000000 ", user, self.required)
        self.assertEqual(cm.exception.code, "invalid_friend_id")
        ensure.assert_not_called()
        self.assertIsNone(CustomUser.objects.get(pk=user.pk).steam_account_id)
        self.assertEqual(self.outcomes(user), dict.fromkeys(OUTCOMES))
        cache.set(cached_exists_key(123), True)
        with patch(ENSURE, return_value=True) as ensure:
            self.assertIs(
                check_signup_friend_id(" 123 ", user, self.required),
                FriendIdCheck.CONFIRMED,
            )
        ensure.assert_called_once_with(123, budget_user=user)

    def test_no_stored_id_skips(self) -> None:
        with patch(ENSURE) as ensure:
            self.assertIs(
                check_signup_friend_id(None, self.make_user(), self.required),
                FriendIdCheck.SKIPPED,
            )
        ensure.assert_not_called()

    def test_error_status_mapping(self) -> None:
        self.assertEqual(friend_id_error_status("steam_unreachable_recheck"), 503)
        self.assertEqual(friend_id_error_status("steam_lookup_rate_limited"), 429)
        self.assertEqual(
            friend_id_error_status("steam_account_verified_elsewhere"), 403
        )
        self.assertEqual(friend_id_error_status("steam_account_not_found"), 400)
        self.assertEqual(friend_id_error_status(None), 400)
        self.assertIn("{id}", UNCONFIRMED_NOTICE)

    def test_explicit_recheck_flagged_unreachable_refuses(self) -> None:
        user = self.flagged(810093)
        with patch(ENSURE, return_value=None):
            with self.assertRaises(DjangoValidationError) as cm:
                recheck_stored_friend_id(user, explicit=True)
        self.assertEqual(cm.exception.code, "steam_unreachable_recheck")


@LOOKUP_ON
class CheckSignupFriendIdTransportTests(_Helpers, TransactionTestCase):
    def setUp(self) -> None:
        cache.clear()
        self.org = Organization.objects.create(name="Friend ID Org")
        self.event = Event.objects.create(
            name="Friend ID Event",
            organization=self.org,
            game_type=GameType.DOTA2,
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            require_steam_id=True,
        )
        self._n = 0
        log_patcher = patch.object(account_lookup, "log")
        log_patcher.start()
        self.addCleanup(log_patcher.stop)

    def user_with(self, account_id: int, **fields: object) -> CustomUser:
        self._n += 1
        user = CustomUser.objects.create_user(
            username=f"fid_transport_{self._n}", password="x"
        )
        self.stored(user, account_id, **fields)
        return user

    def fetch(self, **kwargs: Any) -> MagicMock:
        patcher = patch.object(account_lookup, "_fetch", **kwargs)
        fetch = patcher.start()
        self.addCleanup(patcher.stop)
        return fetch

    def test_stored_recheck_not_charged(self) -> None:
        user = self.user_with(820001)
        budget = user_budget_key(user.pk)
        cache.set(budget, USER_LOOKUP_LIMIT + 5, 3600)
        fetch = self.fetch(return_value=EXISTS)
        self.assertIs(
            check_signup_friend_id(None, user, self.event), FriendIdCheck.CONFIRMED
        )
        fetch.assert_called_once()
        self.assertEqual(cache.get(budget), USER_LOOKUP_LIMIT + 5)

    def test_global_budget_exhausted_unconfirmed_and_recorded(self) -> None:
        user = self.user_with(820002)
        fetch = self.fetch(return_value=EXISTS)
        with patch.object(account_lookup, "GLOBAL_LOOKUP_LIMIT", 0):
            self.assertIs(
                check_signup_friend_id(None, user, self.event),
                FriendIdCheck.UNCONFIRMED,
            )
        self.assertEqual(fetch.call_count, 0)
        user.refresh_from_db()
        self.assertTrue(user.steam_account_unconfirmed)

    def test_new_id_global_budget_exhausted_unconfirmed(self) -> None:
        user = CustomUser.objects.create_user(username="fid_budget", password="x")
        fetch = self.fetch(return_value=EXISTS)
        with patch.object(account_lookup, "GLOBAL_LOOKUP_LIMIT", 0):
            self.assertIs(
                check_signup_friend_id("820041", user, self.event),
                FriendIdCheck.UNCONFIRMED,
            )
        self.assertEqual(fetch.call_count, 0)

    def test_web_new_id_global_budget_exhausted_admitted_unconfirmed(self) -> None:
        user = CustomUser.objects.create_user(username="fid_budget_web", password="x")
        self.fetch(return_value=EXISTS)
        api = APIClient()
        api.force_authenticate(user)
        with patch.object(account_lookup, "GLOBAL_LOOKUP_LIMIT", 0):
            resp = api.post(
                f"/api/events/{self.event.pk}/signup/",
                {"intent": "rsvp", "profile": {"steam_account_id": "820042"}},
                format="json",
            )
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(
            resp.json()["friend_id_notice"], UNCONFIRMED_NOTICE.format(id=820042)
        )
        row = CustomUser.objects.nocache().get(pk=user.pk)
        self.assertEqual(row.steam_account_id, 820042)
        self.assertIsNotNone(row.steam_account_lookup_failed_at)
        self.assertTrue(row.steam_account_unconfirmed)

    def test_same_flagged_id_reentered_fresh_fetch(self) -> None:
        user = self.user_with(820003, steam_account_not_found_at=timezone.now())
        cache.set(cached_exists_key(820003), False)
        fetch = self.fetch(return_value=EXISTS)
        self.assertIs(
            check_signup_friend_id("820003", user, self.event),
            FriendIdCheck.CONFIRMED,
        )
        fetch.assert_called_once()
        row = self.outcomes(user)
        self.assertIsNone(row["steam_account_not_found_at"])
        self.assertIsNotNone(row["steam_account_exists_checked_at"])

    def test_network_false(self) -> None:
        fetch = self.fetch(return_value=EXISTS)
        found = self.user_with(820010)
        cache.set(cached_exists_key(820010), True)
        self.assertIs(
            check_signup_friend_id(None, found, self.event, network=False),
            FriendIdCheck.CONFIRMED,
        )
        self.assertIsNotNone(self.outcomes(found)["steam_account_exists_checked_at"])

        missing = self.user_with(820011)
        cache.set(cached_exists_key(820011), False)
        with self.assertRaises(DjangoValidationError) as cm:
            check_signup_friend_id(None, missing, self.event, network=False)
        self.assertEqual(cm.exception.code, "steam_account_not_found")
        self.assertIsNotNone(self.outcomes(missing)["steam_account_not_found_at"])

        down = self.user_with(820012)
        cache.set(unreachable_key(820012), True)
        self.assertIs(
            check_signup_friend_id(None, down, self.event, network=False),
            FriendIdCheck.UNCONFIRMED,
        )
        self.assertIsNotNone(self.outcomes(down)["steam_account_lookup_failed_at"])

        unknown = self.user_with(820013)
        self.assertIs(
            check_signup_friend_id(None, unknown, self.event, network=False),
            FriendIdCheck.NEEDS_LOOKUP,
        )
        self.assertEqual(self.outcomes(unknown), dict.fromkeys(OUTCOMES))
        flagged = self.user_with(820014, steam_account_not_found_at=timezone.now())
        self.assertIs(
            check_signup_friend_id("820014", flagged, self.event, network=False),
            FriendIdCheck.NEEDS_LOOKUP,
        )
        self.assertEqual(fetch.call_count, 0)

    def test_repeated_unreachable_checks_fetch_once(self) -> None:
        user = self.user_with(820020)
        fetch = self.fetch(side_effect=requests.Timeout("slow"))
        for _ in range(2):
            self.assertIs(
                check_signup_friend_id(None, user, self.event),
                FriendIdCheck.UNCONFIRMED,
            )
        fetch.assert_called_once()
        self.assertIsNotNone(self.outcomes(user)["steam_account_lookup_failed_at"])

    def test_record_outside_transaction(self) -> None:
        user = self.user_with(820030)
        self.assertFalse(connection.in_atomic_block)
        with patch("common.cache_utils.invalidate_obj") as invalidate:
            record_friend_id_lookup(user, True)
        self.assertIn(user, [c.args[0] for c in invalidate.call_args_list])
        self.assertIsNotNone(self.outcomes(user)["steam_account_exists_checked_at"])
