import time
from typing import Any
from unittest.mock import MagicMock, patch

import requests
from django.core.cache import cache
from django.db import transaction
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from app.models import CustomUser
from steam.services import account_lookup
from steam.services.account_lookup import (
    STEAM_ACCOUNT_FOUND_TTL,
    STEAM_ACCOUNT_MISSING_TTL,
    STEAM_ACCOUNT_UNREACHABLE_TTL,
    USER_LOOKUP_LIMIT,
    SteamLookupRateLimited,
    cached_exists_key,
    ensure_steam_account_exists,
    lookup_enabled_for,
    lookup_stub,
    steam_account_exists,
    steam_account_unreachable,
    stub_key,
    unreachable_key,
    user_budget_key,
)
from steam.utils.steam_api_caller import SteamAPIKeyMissing

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
ACCOUNT_ID = 123


def _api(payload: Any = None, side_effect: BaseException | None = None) -> MagicMock:
    api_cls = MagicMock()
    method = api_cls.return_value.get_player_summaries
    if side_effect is not None:
        method.side_effect = side_effect
    else:
        method.return_value = payload
    return api_cls


def _failure_reasons(log: MagicMock) -> list[str]:
    return [
        c.kwargs["reason"]
        for c in log.warning.call_args_list
        if c.args and c.args[0] == "steam_account_lookup_failed"
    ]


@override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True, CACHES=LOCMEM)
class SteamAccountExistsTest(SimpleTestCase):
    def setUp(self) -> None:
        cache.clear()
        log_patcher = patch.object(account_lookup, "log")
        self.log = log_patcher.start()
        self.addCleanup(log_patcher.stop)

    def _run(self, api_cls: MagicMock, account_id: int = ACCOUNT_ID) -> bool | None:
        with patch.object(account_lookup, "SteamAPI", api_cls):
            return steam_account_exists(account_id)

    def test_found_true_cached_one_hour(self) -> None:
        api_cls = _api({"response": {"players": [{}]}})
        with patch.object(account_lookup.cache, "set", wraps=cache.set) as spy:
            self.assertIs(self._run(api_cls), True)
        self.assertIs(cache.get(cached_exists_key(ACCOUNT_ID)), True)
        self.assertEqual(spy.call_args.args[2], STEAM_ACCOUNT_FOUND_TTL)
        self.assertEqual(STEAM_ACCOUNT_FOUND_TTL, 3600)
        steamids = api_cls.return_value.get_player_summaries.call_args.args[0]
        self.assertEqual(steamids, ACCOUNT_ID + CustomUser.STEAM_ID_64_BASE)
        self.assertEqual(
            api_cls.return_value.get_player_summaries.call_args.kwargs["timeout"],
            (1.0, 1.5),
        )

    def test_empty_false_cached_fifteen_min(self) -> None:
        with patch.object(account_lookup.cache, "set", wraps=cache.set) as spy:
            self.assertIs(self._run(_api({"response": {"players": []}})), False)
        self.assertIs(cache.get(cached_exists_key(ACCOUNT_ID)), False)
        self.assertEqual(spy.call_args.args[2], STEAM_ACCOUNT_MISSING_TTL)
        self.assertEqual(STEAM_ACCOUNT_MISSING_TTL, 900)

    def _assert_fail_open(self, api_cls: MagicMock) -> None:
        self.assertIsNone(self._run(api_cls))
        self.assertIsNone(cache.get(cached_exists_key(ACCOUNT_ID)))
        self.assertEqual(len(_failure_reasons(self.log)), 1)
        self.assertTrue(_failure_reasons(self.log)[0])

    def test_http_none_fails_open_not_cached(self) -> None:
        self._assert_fail_open(_api(None))

    def test_missing_key_fails_open(self) -> None:
        api_cls = MagicMock(side_effect=SteamAPIKeyMissing("no key"))
        self._assert_fail_open(api_cls)
        self.assertEqual(_failure_reasons(self.log), ["missing_api_key"])

    def test_other_value_error_not_labelled_missing_key(self) -> None:
        self._assert_fail_open(_api(side_effect=ValueError("boom")))
        self.assertEqual(_failure_reasons(self.log), ["ValueError"])

    def test_json_decode_error_fails_open(self) -> None:
        err = requests.exceptions.JSONDecodeError("bad", "doc", 0)
        self._assert_fail_open(_api(side_effect=err))

    def test_malformed_body_fails_open(self) -> None:
        self._assert_fail_open(_api({"foo": 1}))

    def test_players_not_a_list_fails_open(self) -> None:
        self._assert_fail_open(_api({"response": {"players": "x"}}))

    def test_budget_timeout_fails_open(self) -> None:
        api_cls = MagicMock()

        def slow(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
            time.sleep(0.3)
            return {"response": {"players": [{}]}}

        api_cls.return_value.get_player_summaries.side_effect = slow
        with patch.object(account_lookup, "STEAM_ACCOUNT_LOOKUP_BUDGET_S", 0.05):
            self._assert_fail_open(api_cls)
        self.assertEqual(_failure_reasons(self.log), ["timeout"])

    def test_cache_hit_no_http(self) -> None:
        cache.set(cached_exists_key(ACCOUNT_ID), True, 60)
        api_cls = _api({"response": {"players": []}})
        self.assertIs(self._run(api_cls), True)
        api_cls.assert_not_called()

    @override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=False)
    def test_disabled_returns_none_no_http(self) -> None:
        cache.set(cached_exists_key(ACCOUNT_ID), True, 60)
        api_cls = _api({"response": {"players": [{}]}})
        self.assertIsNone(self._run(api_cls))
        api_cls.assert_not_called()

    def test_cache_only_miss_returns_none_no_http(self) -> None:
        api_cls = _api({"response": {"players": [{}]}})
        with patch.object(account_lookup, "SteamAPI", api_cls):
            self.assertIsNone(steam_account_exists(ACCOUNT_ID, cache_only=True))
            cache.set(cached_exists_key(ACCOUNT_ID), False, 60)
            self.assertIs(steam_account_exists(ACCOUNT_ID, cache_only=True), False)
        api_cls.assert_not_called()

    def test_user_budget_raises_after_ten(self) -> None:
        user = CustomUser(pk=4242)
        api_cls = _api({"response": {"players": [{}]}})
        with patch.object(account_lookup, "SteamAPI", api_cls):
            for i in range(10):
                self.assertIs(
                    ensure_steam_account_exists(1000 + i, budget_user=user), True
                )
            with self.assertRaises(SteamLookupRateLimited):
                ensure_steam_account_exists(2000, budget_user=user)
            self.assertIs(ensure_steam_account_exists(1000, budget_user=user), True)
            self.assertIs(
                ensure_steam_account_exists(3000, budget_user=CustomUser(pk=4243)),
                True,
            )
        self.assertEqual(api_cls.return_value.get_player_summaries.call_count, 11)

    def test_unsaved_budget_user_not_charged(self) -> None:
        api_cls = _api({"response": {"players": [{}]}})
        with patch.object(account_lookup, "SteamAPI", api_cls):
            for i in range(12):
                self.assertIs(
                    ensure_steam_account_exists(5000 + i, budget_user=CustomUser()),
                    True,
                )
        self.assertIsNone(cache.get("steam_lookup_budget:user:None"))

    def test_global_cap_fails_open(self) -> None:
        api_cls = _api({"response": {"players": [{}]}})
        with (
            patch.object(account_lookup, "GLOBAL_LOOKUP_LIMIT", 2),
            patch.object(account_lookup, "SteamAPI", api_cls),
        ):
            self.assertIs(steam_account_exists(1), True)
            self.assertIs(
                ensure_steam_account_exists(2, budget_user=CustomUser(pk=1)), True
            )
            self.assertIsNone(steam_account_exists(3))
        self.assertEqual(api_cls.return_value.get_player_summaries.call_count, 2)
        self.assertIsNone(cache.get(cached_exists_key(3)))
        events = [c.args[0] for c in self.log.warning.call_args_list]
        self.assertIn("steam_account_lookup_budget_exhausted", events)


@override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True, CACHES=LOCMEM)
class SteamAccountExistsAtomicTest(TransactionTestCase):
    def setUp(self) -> None:
        cache.clear()

    def test_in_atomic_block_miss_no_http(self) -> None:
        api_cls = _api({"response": {"players": [{}]}})
        with (
            patch.object(account_lookup, "SteamAPI", api_cls),
            patch.object(account_lookup, "log") as log,
        ):
            with transaction.atomic():
                self.assertIsNone(steam_account_exists(ACCOUNT_ID))
                self.assertIsNone(
                    ensure_steam_account_exists(
                        ACCOUNT_ID, budget_user=CustomUser(pk=7)
                    )
                )
            api_cls.assert_not_called()
            errors = [c.args[0] for c in log.error.call_args_list]
            self.assertEqual(errors.count("steam_account_lookup_in_atomic"), 2)

            self.assertIs(steam_account_exists(ACCOUNT_ID), True)
            api_cls.return_value.get_player_summaries.assert_called_once()

            with transaction.atomic():
                self.assertIs(steam_account_exists(ACCOUNT_ID), True)


FOUND: dict[str, Any] = {"response": {"players": [{}]}}
MISSING: dict[str, Any] = {"response": {"players": []}}


@override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True, CACHES=LOCMEM)
class UnreachableCacheAndFreshTest(TransactionTestCase):
    def setUp(self) -> None:
        cache.clear()
        self.user = CustomUser(pk=9001)
        self.budget = user_budget_key(self.user.pk)
        log_patcher = patch.object(account_lookup, "log")
        self.log = log_patcher.start()
        self.addCleanup(log_patcher.stop)

    def _fetch(self, **kwargs: Any) -> MagicMock:
        patcher = patch.object(account_lookup, "_fetch", **kwargs)
        fetch = patcher.start()
        self.addCleanup(patcher.stop)
        return fetch

    def test_keys(self) -> None:
        self.assertEqual(unreachable_key(5), "steam_account_unreachable:5")
        self.assertEqual(stub_key(5), "steam_account_lookup_stub:5")
        self.assertEqual(user_budget_key(7), "steam_lookup_budget:user:7")
        self.assertEqual(STEAM_ACCOUNT_UNREACHABLE_TTL, 120)

    def test_failure_sets_unreachable_key(self) -> None:
        fetch = self._fetch(side_effect=requests.Timeout("slow"))
        with patch.object(account_lookup.cache, "set", wraps=cache.set) as spy:
            self.assertIsNone(
                ensure_steam_account_exists(ACCOUNT_ID, budget_user=self.user)
            )
        fetch.assert_called_once()
        self.assertIs(cache.get(unreachable_key(ACCOUNT_ID)), True)
        self.assertIsNone(cache.get(cached_exists_key(ACCOUNT_ID)))
        unreachable_sets = [
            c for c in spy.call_args_list if c.args[0] == unreachable_key(ACCOUNT_ID)
        ]
        self.assertEqual(len(unreachable_sets), 1)
        self.assertEqual(unreachable_sets[0].args[2], STEAM_ACCOUNT_UNREACHABLE_TTL)

    def test_unreachable_short_circuits_without_fetch_or_budget(self) -> None:
        fetch = self._fetch(side_effect=requests.Timeout("slow"))
        self.assertIsNone(
            ensure_steam_account_exists(ACCOUNT_ID, budget_user=self.user)
        )
        self.assertEqual(fetch.call_count, 1)
        charged = cache.get(self.budget)
        self.assertEqual(charged, 1)

        self.assertIsNone(
            ensure_steam_account_exists(ACCOUNT_ID, budget_user=self.user)
        )
        self.assertIsNone(steam_account_exists(ACCOUNT_ID))
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(cache.get(self.budget), charged)

    def test_global_budget_exhaustion_returns_none_without_unreachable_key(
        self,
    ) -> None:
        fetch = self._fetch(return_value=FOUND)
        with patch.object(account_lookup, "GLOBAL_LOOKUP_LIMIT", 0):
            self.assertIsNone(
                ensure_steam_account_exists(ACCOUNT_ID, budget_user=self.user)
            )
        self.assertEqual(fetch.call_count, 0)
        self.assertIsNone(cache.get(unreachable_key(ACCOUNT_ID)))
        self.assertFalse(steam_account_unreachable(ACCOUNT_ID))
        reasons = [
            c.kwargs.get("reason")
            for c in self.log.warning.call_args_list
            if c.args[0] == "steam_account_lookup_budget_exhausted"
        ]
        self.assertEqual(reasons, ["global_limit"])

    def test_fresh_skips_cached_value_and_fetches(self) -> None:
        cache.set(cached_exists_key(ACCOUNT_ID), False, 60)
        fetch = self._fetch(return_value=FOUND)
        self.assertIs(
            ensure_steam_account_exists(ACCOUNT_ID, budget_user=self.user, fresh=True),
            True,
        )
        fetch.assert_called_once()
        self.assertEqual(cache.get(self.budget), 1)
        self.assertIs(cache.get(cached_exists_key(ACCOUNT_ID)), True)

    def test_fresh_rate_limited_keeps_cached_value(self) -> None:
        cache.set(cached_exists_key(ACCOUNT_ID), False, 60)
        cache.set(self.budget, USER_LOOKUP_LIMIT, 60)
        fetch = self._fetch(return_value=FOUND)
        with self.assertRaises(SteamLookupRateLimited):
            ensure_steam_account_exists(ACCOUNT_ID, budget_user=self.user, fresh=True)
        self.assertEqual(fetch.call_count, 0)
        self.assertIs(cache.get(cached_exists_key(ACCOUNT_ID)), False)

    def test_fresh_still_returns_none_in_atomic(self) -> None:
        cache.set(cached_exists_key(ACCOUNT_ID), False, 60)
        fetch = self._fetch(return_value=FOUND)
        with transaction.atomic():
            self.assertIsNone(
                ensure_steam_account_exists(
                    ACCOUNT_ID, budget_user=self.user, fresh=True
                )
            )
        self.assertEqual(fetch.call_count, 0)
        self.assertIs(cache.get(cached_exists_key(ACCOUNT_ID)), False)
        self.assertIsNone(cache.get(self.budget))
        errors = [c.args[0] for c in self.log.error.call_args_list]
        self.assertEqual(errors, ["steam_account_lookup_in_atomic"])

    def test_fresh_with_unreachable_key_no_fetch_no_charge(self) -> None:
        cache.set(cached_exists_key(ACCOUNT_ID), False, 60)
        cache.set(unreachable_key(ACCOUNT_ID), True, 60)
        fetch = self._fetch(return_value=FOUND)
        self.assertIsNone(
            ensure_steam_account_exists(ACCOUNT_ID, budget_user=self.user, fresh=True)
        )
        self.assertEqual(fetch.call_count, 0)
        self.assertIsNone(cache.get(self.budget))
        self.assertIs(cache.get(cached_exists_key(ACCOUNT_ID)), False)

    def test_cached_value_wins_over_unreachable_key(self) -> None:
        cache.set(cached_exists_key(ACCOUNT_ID), False, 60)
        cache.set(unreachable_key(ACCOUNT_ID), True, 60)
        fetch = self._fetch(return_value=FOUND)
        self.assertIs(
            ensure_steam_account_exists(ACCOUNT_ID, budget_user=self.user), False
        )
        self.assertIs(steam_account_exists(ACCOUNT_ID), False)
        self.assertEqual(fetch.call_count, 0)

    def test_charge_budget_false_does_not_charge_or_raise(self) -> None:
        cache.set(self.budget, USER_LOOKUP_LIMIT + 5, 60)
        fetch = self._fetch(return_value=MISSING)
        self.assertIs(
            ensure_steam_account_exists(
                ACCOUNT_ID, budget_user=self.user, charge_budget=False
            ),
            False,
        )
        fetch.assert_called_once()
        self.assertEqual(cache.get(self.budget), USER_LOOKUP_LIMIT + 5)

    def test_steam_account_unreachable_reads_cache_only(self) -> None:
        fetch = self._fetch(return_value=FOUND)
        self.assertFalse(steam_account_unreachable(ACCOUNT_ID))
        cache.set(unreachable_key(ACCOUNT_ID), True, 60)
        self.assertTrue(steam_account_unreachable(ACCOUNT_ID))
        self.assertEqual(fetch.call_count, 0)


@override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=False, CACHES=LOCMEM)
class LookupStubTest(TransactionTestCase):
    def setUp(self) -> None:
        cache.clear()
        self.user = CustomUser(pk=9002)
        log_patcher = patch.object(account_lookup, "log")
        self.log = log_patcher.start()
        self.addCleanup(log_patcher.stop)
        fetch_patcher = patch.object(account_lookup, "_fetch", return_value=FOUND)
        self.fetch = fetch_patcher.start()
        self.addCleanup(fetch_patcher.stop)

    def _test_env(self, value: bool) -> None:
        patcher = patch.object(account_lookup, "isTestEnvironment", return_value=value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_stub_replaces_transport(self) -> None:
        self._test_env(True)
        cases: list[tuple[str, bool | None]] = [
            ("exists", True),
            ("missing", False),
            ("unreachable", None),
        ]
        for offset, (stub, expected) in enumerate(cases):
            account_id = ACCOUNT_ID + offset
            with self.subTest(stub=stub):
                cache.set(stub_key(account_id), stub, 60)
                self.assertEqual(lookup_stub(account_id), stub)
                self.assertTrue(lookup_enabled_for(account_id))
                self.assertIs(
                    ensure_steam_account_exists(account_id, budget_user=self.user),
                    expected,
                )
                self.assertEqual(cache.get(user_budget_key(self.user.pk)), offset + 1)
                if expected is None:
                    self.assertIs(cache.get(unreachable_key(account_id)), True)
                    self.assertIsNone(cache.get(cached_exists_key(account_id)))
                else:
                    self.assertIs(cache.get(cached_exists_key(account_id)), expected)
        self.assertEqual(self.fetch.call_count, 0)
        reasons = [
            c.kwargs["reason"]
            for c in self.log.warning.call_args_list
            if c.args[0] == "steam_account_lookup_failed"
        ]
        self.assertEqual(reasons, ["stub_unreachable"])

    def test_unstubbed_id_stays_disabled(self) -> None:
        self._test_env(True)
        self.assertIsNone(lookup_stub(ACCOUNT_ID))
        self.assertFalse(lookup_enabled_for(ACCOUNT_ID))
        self.assertIsNone(
            ensure_steam_account_exists(ACCOUNT_ID, budget_user=self.user)
        )
        self.assertEqual(self.fetch.call_count, 0)
        self.assertIsNone(cache.get(user_budget_key(self.user.pk)))

    def test_stub_honours_in_atomic(self) -> None:
        self._test_env(True)
        cache.set(stub_key(ACCOUNT_ID), "exists", 60)
        with transaction.atomic():
            self.assertIsNone(
                ensure_steam_account_exists(ACCOUNT_ID, budget_user=self.user)
            )
            self.assertIsNone(steam_account_exists(ACCOUNT_ID))
        self.assertEqual(self.fetch.call_count, 0)
        self.assertIsNone(cache.get(cached_exists_key(ACCOUNT_ID)))
        errors = [c.args[0] for c in self.log.error.call_args_list]
        self.assertEqual(errors.count("steam_account_lookup_in_atomic"), 2)

    def test_stub_ignored_outside_test_environment(self) -> None:
        self._test_env(False)
        cache.set(stub_key(ACCOUNT_ID), "exists", 60)
        self.assertIsNone(lookup_stub(ACCOUNT_ID))
        self.assertFalse(lookup_enabled_for(ACCOUNT_ID))
        self.assertIsNone(
            ensure_steam_account_exists(ACCOUNT_ID, budget_user=self.user)
        )
        self.assertIsNone(steam_account_exists(ACCOUNT_ID))
        self.assertEqual(self.fetch.call_count, 0)

    def test_unknown_stub_value_ignored(self) -> None:
        self._test_env(True)
        cache.set(stub_key(ACCOUNT_ID), "bogus", 60)
        self.assertIsNone(lookup_stub(ACCOUNT_ID))
        self.assertFalse(lookup_enabled_for(ACCOUNT_ID))

    @override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True)
    def test_stub_overrides_real_transport_when_enabled(self) -> None:
        self._test_env(True)
        cache.set(stub_key(ACCOUNT_ID), "missing", 60)
        self.assertIs(steam_account_exists(ACCOUNT_ID), False)
        self.assertEqual(self.fetch.call_count, 0)
