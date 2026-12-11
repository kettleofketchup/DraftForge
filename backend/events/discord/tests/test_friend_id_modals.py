from datetime import timedelta
from typing import Any
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.utils import timezone
from pydantic import ValidationError as PydanticValidationError
from rest_framework.test import APIClient

from app.models import CustomUser, GameType
from events.constants import EventState
from events.discord import (
    handle_rank_medal_select,
    handle_signup_button,
    handle_signup_modal_submit,
    handle_tentative_button,
)
from events.discord._shared import _direct_signup
from events.discord.friend_id import TENTATIVE_NOT_FOUND_MESSAGE
from events.discord.providers.base import DefaultHandler
from events.discord.providers.deadlock import DeadlockHandler
from events.discord.providers.dota import DotaHandler
from events.models import Event, EventSignup, SignupStatus
from events.schemas import DotaModalConfig, SignupActionResponse
from events.tests.base import EventTestCase
from events.tests.test_signup_endpoint import ENSURE, LOCMEM, NOTICE, fake_ensure
from org.membership import resolve_or_create_org_user
from org.models import Organization, OrgUser
from org.models_profiles import PlayerDeadlockProfile, PlayerDotaProfile
from steam.services import account_lookup
from steam.services.account_lookup import (
    USER_LOOKUP_LIMIT,
    SteamLookupRateLimited,
    cached_exists_key,
    unreachable_key,
    user_budget_key,
)
from user.models import PositionsModel


class FriendIdModalTests(EventTestCase):
    def _org_user(self, user: CustomUser) -> OrgUser:
        return resolve_or_create_org_user(user, self.org)

    def _taken_friend_id(self) -> str:
        other = self.make_user()
        other.steam_account_id = 818181
        other.save()
        return "818181"

    def test_deadlock_modal_rejects_bad_friend_id(self) -> None:
        ev = self.make_event(game_type=GameType.DEADLOCK)
        for fid in ("abc", "9" * 21, self._taken_friend_id()):
            with self.subTest(fid=fid):
                u = self.make_user()
                ou = self._org_user(u)
                result = DeadlockHandler().apply_modal_submit(
                    ev,
                    ou,
                    u,
                    {"friend_id": fid, "deadlock_rank": "Ritualist"},
                )
                self.assertEqual(result["action"], "error")
                self.assertTrue(result["message"])
                self.assertFalse(
                    PlayerDeadlockProfile.objects.filter(org_user=ou).exists()
                )
                self.assertFalse(EventSignup.objects.filter(event=ev, user=u).exists())

    def test_deadlock_modal_saves_stripped_friend_id(self) -> None:
        ev = self.make_event(game_type=GameType.DEADLOCK)
        u = self.make_user()
        ou = self._org_user(u)
        result = DeadlockHandler().apply_modal_submit(
            ev,
            ou,
            u,
            {"friend_id": " 515151 ", "deadlock_rank": "Ritualist"},
        )
        self.assertEqual(result["action"], "signed_up")
        u.refresh_from_db()
        self.assertEqual(u.steam_account_id, 515151)
        self.assertEqual(u.steamid, 515151 + CustomUser.STEAM_ID_64_BASE)

    def test_modals_fill_the_user_with_ids_above_signed_32_bit(self) -> None:
        cases = (
            (DeadlockHandler(), GameType.DEADLOCK, {"deadlock_rank": "Ritualist"}),
            (DotaHandler(), GameType.DOTA2, {"rank_status": "active"}),
        )
        for offset, (handler, game_type, extra) in enumerate(cases):
            with self.subTest(game_type=game_type):
                ev = self.make_event(game_type=game_type)
                u = self.make_user()
                fid = 2**32 - 1 - offset
                result = handler.apply_modal_submit(
                    ev, self._org_user(u), u, {"friend_id": str(fid), **extra}
                )
                self.assertNotEqual(result["action"], "error", result)
                u.refresh_from_db()
                self.assertEqual(u.steam_account_id, fid)

    def test_modals_refuse_a_different_friend_id(self) -> None:
        cases = (
            (DeadlockHandler(), GameType.DEADLOCK, {"deadlock_rank": "Ritualist"}),
            (DotaHandler(), GameType.DOTA2, {"rank_status": "active"}),
        )
        for offset, (handler, game_type, extra) in enumerate(cases):
            with self.subTest(game_type=game_type):
                ev = self.make_event(game_type=game_type)
                u = self.make_user()
                u.steam_account_id = 909090 + offset
                u.save()
                result = handler.apply_modal_submit(
                    ev, self._org_user(u), u, {"friend_id": "121212", **extra}
                )
                self.assertEqual(result["action"], "error")
                self.assertIn("already set", result["message"])
                u.refresh_from_db()
                self.assertEqual(u.steam_account_id, 909090 + offset)
                self.assertFalse(EventSignup.objects.filter(event=ev, user=u).exists())

    def test_modals_accept_the_same_friend_id(self) -> None:
        ev = self.make_event(game_type=GameType.DEADLOCK)
        u = self.make_user()
        u.steam_account_id = 343434
        u.save()
        result = DeadlockHandler().apply_modal_submit(
            ev, self._org_user(u), u, {"friend_id": "343434", "deadlock_rank": "R"}
        )
        self.assertEqual(result["action"], "signed_up")
        u.refresh_from_db()
        self.assertEqual(u.steam_account_id, 343434)

    def test_prefill_reads_the_user(self) -> None:
        u = self.make_user()
        ou = self._org_user(u)
        self.assertEqual(DotaHandler().prefill(ou), {"friend_id": ""})
        u.steam_account_id = 3000000000
        u.save()
        for handler in (DotaHandler(), DeadlockHandler()):
            with self.subTest(handler=type(handler).__name__):
                self.assertEqual(handler.prefill(ou), {"friend_id": "3000000000"})

    def test_deadlock_friend_id_refreshes_codes_on_other_signups(self) -> None:
        dota_ev = self.make_event(auto_approve=False, require_steam_id=True)
        u = self.make_user()
        held = EventSignup.objects.create(
            event=dota_ev,
            user=u,
            status=SignupStatus.RSVP,
            unmet_requirements=["steam_id_missing"],
        )
        result = DeadlockHandler().apply_modal_submit(
            self.make_event(game_type=GameType.DEADLOCK),
            self._org_user(u),
            u,
            {"friend_id": "535353", "deadlock_rank": "Ritualist"},
        )
        self.assertEqual(result["action"], "signed_up")
        held.refresh_from_db()
        self.assertEqual(held.unmet_requirements, [])

    def test_dota_modal_rejects_bad_friend_id(self) -> None:
        ev = self.make_event()
        for fid in ("abc", "9" * 21, self._taken_friend_id()):
            with self.subTest(fid=fid):
                u = self.make_user()
                ou = self._org_user(u)
                result = DotaHandler().apply_modal_submit(
                    ev, ou, u, {"friend_id": fid, "rank_status": "active"}
                )
                self.assertEqual(result["action"], "error")
                self.assertTrue(result["message"])
                self.assertFalse(PlayerDotaProfile.objects.filter(org_user=ou).exists())
                self.assertFalse(EventSignup.objects.filter(event=ev, user=u).exists())


class FriendIdModalLoggingTests(EventTestCase):
    def _assert_logged(self, module: str, handler: object, ev: object) -> None:
        u = self.make_user()
        ou = resolve_or_create_org_user(u, self.org)
        with patch(f"events.discord.providers.{module}.log") as log:
            result = handler.apply_modal_submit(
                ev,
                ou,
                u,
                {
                    "friend_id": "abc",
                    "deadlock_rank": "Ritualist",
                    "rank_status": "active",
                },
            )
        self.assertEqual(result["action"], "error")
        log.info.assert_any_call(
            "signup_input_rejected",
            system="discord",
            subsystem="interaction",
            reason="invalid_friend_id",
        )
        for call in log.info.call_args_list:
            self.assertNotIn("abc", call.kwargs.values())

    def test_deadlock_logs_rejection(self) -> None:
        self._assert_logged(
            "deadlock", DeadlockHandler(), self.make_event(game_type=GameType.DEADLOCK)
        )

    def test_dota_logs_rejection(self) -> None:
        self._assert_logged("dota", DotaHandler(), self.make_event())


class DotaModalDirectSignupTests(EventTestCase):
    def test_fresh_friend_id_then_direct_signup_is_approved(self) -> None:
        ev = self.make_event(require_steam_id=True)
        u = self.make_user()
        ou = resolve_or_create_org_user(u, self.org)
        result = DotaHandler().apply_modal_submit(ev, ou, u, {"friend_id": "626262"})
        self.assertEqual(result["action"], "needs_rank_status")
        reply = _direct_signup(ev, u)
        self.assertEqual(reply["status"], SignupStatus.APPROVED)
        u.refresh_from_db()
        self.assertEqual(u.steam_account_id, 626262)


@override_settings(
    STEAM_ACCOUNT_LOOKUP_ENABLED=True,
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class ModalSubmitSteamLookupTests(EventTestCase):
    ENSURE = "events.eligibility.steam.ensure_steam_account_exists"
    CASES = (
        (GameType.DOTA2, {"rank_status": "active"}),
        (GameType.DEADLOCK, {"deadlock_rank": "Ritualist"}),
    )

    def setUp(self) -> None:
        cache.clear()

    def _submit(self, game_type: int, extra: dict, fid: str) -> tuple[dict, CustomUser]:
        ev = self.make_event(game_type=game_type, require_steam_id=True)
        user = self.make_user()
        user.discordId = f"55500{user.pk}"
        user.save()
        result = handle_signup_modal_submit(
            event_id=ev.pk,
            discord_user_id=user.discordId,
            game_type=game_type,
            values={"friend_id": fid, **extra},
        )
        self.assertFalse(EventSignup.objects.filter(event=ev, user=user).exists())
        user.refresh_from_db()
        return result, user

    def test_modal_submit_not_found_message(self) -> None:
        for game_type, extra in self.CASES:
            with self.subTest(game_type=game_type):
                with patch(self.ENSURE, return_value=False):
                    result, user = self._submit(game_type, extra, "646464")
                self.assertEqual(result["action"], "refused")
                self.assertIn("Friend ID 646464", result["message"])
                self.assertIsNone(user.steam_account_id)

    def test_modal_submit_rate_limited_message(self) -> None:
        for game_type, extra in self.CASES:
            with self.subTest(game_type=game_type):
                with patch(self.ENSURE, side_effect=SteamLookupRateLimited()):
                    result, user = self._submit(game_type, extra, "656565")
                self.assertEqual(result["action"], "error")
                self.assertEqual(
                    result["message"],
                    "Too many Friend ID checks. Try again in an hour.",
                )
                self.assertIsNone(user.steam_account_id)


DISCORD_NOT_FOUND = (
    'Steam has no account with Friend ID {id}. Press "Re-enter Friend ID" and '
    "type the number from your Dota 2 profile or Steam friends page. Entering the "
    "same number checks it with Steam again."
)


class DiscordFriendIdBase(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        self.api = APIClient()

    def member(self, account_id: int | None = None, **fields: object) -> CustomUser:
        user = self.make_user()
        user.discordId = f"77000{user.pk}"
        user.steam_account_id = account_id
        for name, value in fields.items():
            setattr(user, name, value)
        user.save()
        return user

    def complete_dota(self, user: CustomUser) -> None:
        PlayerDotaProfile.objects.create(
            org_user=resolve_or_create_org_user(user, self.org),
            rank_status="active",
            rank_declared_at=timezone.now(),
            rank_medal="Legend",
            pos_1=True,
        )

    def row(self, user: CustomUser) -> CustomUser:
        return CustomUser.objects.nocache().get(pk=user.pk)

    def signed_up(self, user: CustomUser, event: Event) -> bool:
        return EventSignup.objects.filter(event=event, user=user).exists()

    def staff_status(self, user: CustomUser, event: Event) -> object:
        self.api.force_authenticate(self.admin)
        resp = self.api.get(f"/api/events/signups/?event={event.pk}")
        self.assertEqual(resp.status_code, 200, resp.content)
        rows = {row["user"]: row for row in resp.json()}
        return rows[user.pk]["friend_id_status"]

    def assert_not_found_reply(
        self,
        result: dict,
        account_id: int,
        template: str = DISCORD_NOT_FOUND,
        *,
        reentry: bool = True,
    ) -> None:
        self.assertEqual(result["action"], "refused", result)
        self.assertEqual(result["message"], template.format(id=account_id))
        self.assertEqual(
            [reason["code"] for reason in result["reasons"]],
            ["steam_account_not_found"],
        )
        if reentry:
            self.assertEqual(result["prefill"], {"friend_id": ""})
            self.assertTrue(result["modal_config"]["require_steam_id"])
        else:
            self.assertNotIn("modal_config", result)
        SignupActionResponse.model_validate(result)


@override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True, CACHES=LOCMEM)
class SignupButtonFriendIdTests(DiscordFriendIdBase):
    def setUp(self) -> None:
        super().setUp()
        self.event_fid = self.make_event(require_steam_id=True)

    def press(self, user: CustomUser, *, deferred: bool = False) -> dict:
        return handle_signup_button(
            self.event_fid.pk, user.discordId, deferred=deferred
        )

    def test_stored_unchecked_cache_miss_asks_to_confirm(self) -> None:
        user = self.member(870001)
        self.complete_dota(user)
        with patch(ENSURE) as ensure:
            result = self.press(user)
        self.assertEqual(result, {"action": "confirm_signup"})
        SignupActionResponse.model_validate(result)
        ensure.assert_not_called()
        self.assertFalse(self.signed_up(user, self.event_fid))

    def test_deferred_not_found(self) -> None:
        user = self.member(870002)
        self.complete_dota(user)
        with patch(ENSURE, side_effect=fake_ensure(False)):
            result = self.press(user, deferred=True)
        self.assert_not_found_reply(result, 870002)
        self.assertEqual(result["game_type"], GameType.DOTA2)
        self.assertEqual(result["modal_config"]["kind"], "dota")
        self.assertIsNotNone(self.row(user).steam_account_not_found_at)
        self.assertFalse(self.signed_up(user, self.event_fid))

    def test_not_found_keeps_the_provider_prefill(self) -> None:
        user = self.member(870020)
        self.complete_dota(user)
        with (
            patch(ENSURE, side_effect=fake_ensure(False)),
            patch.object(
                DotaHandler,
                "prefill",
                return_value={"friend_id": "870020", "positions": "1"},
            ),
        ):
            result = self.press(user, deferred=True)
        self.assertEqual(result["prefill"], {"friend_id": "", "positions": "1"})

    def test_deferred_unreachable_signs_up_unconfirmed(self) -> None:
        user = self.member(870003)
        self.complete_dota(user)
        with patch(ENSURE, side_effect=fake_ensure(None)):
            result = self.press(user, deferred=True)
        self.assertEqual(result["action"], "signed_up", result)
        self.assertEqual(result["notice"], NOTICE.format(id=870003))
        SignupActionResponse.model_validate(result)
        self.assertIsNotNone(self.row(user).steam_account_lookup_failed_at)
        self.assertEqual(self.staff_status(user, self.event_fid), "unconfirmed")

    def test_deferred_exists_signs_up_without_notice(self) -> None:
        user = self.member(870004)
        self.complete_dota(user)
        with patch(ENSURE, side_effect=fake_ensure(True)):
            result = self.press(user, deferred=True)
        self.assertEqual(result["action"], "signed_up", result)
        self.assertNotIn("notice", result)
        self.assertIsNotNone(self.row(user).steam_account_exists_checked_at)

    def test_undeferred_uses_cached_unreachable(self) -> None:
        user = self.member(870005)
        self.complete_dota(user)
        cache.set(unreachable_key(870005), True, 120)
        with patch(ENSURE) as ensure:
            result = self.press(user)
        ensure.assert_not_called()
        self.assertEqual(result["action"], "signed_up", result)
        self.assertEqual(result["notice"], NOTICE.format(id=870005))
        self.assertEqual(self.staff_status(user, self.event_fid), "unconfirmed")

    def test_undeferred_uses_cached_not_found(self) -> None:
        user = self.member(870006)
        self.complete_dota(user)
        cache.set(cached_exists_key(870006), False, 900)
        with patch(ENSURE) as ensure:
            result = self.press(user)
        ensure.assert_not_called()
        self.assert_not_found_reply(result, 870006)

    def test_needs_modal_makes_no_lookup(self) -> None:
        user = self.member(870007)
        with patch(ENSURE) as ensure:
            result = self.press(user)
        ensure.assert_not_called()
        self.assertEqual(result["action"], "needs_modal")
        self.assertEqual(result["prefill"], {"friend_id": "870007"})

    def test_flagged_member_gets_not_found_without_lookup(self) -> None:
        for complete in (False, True):
            with self.subTest(complete=complete):
                user = self.member(
                    870010 + complete, steam_account_not_found_at=timezone.now()
                )
                if complete:
                    self.complete_dota(user)
                with patch(ENSURE) as ensure:
                    result = self.press(user)
                ensure.assert_not_called()
                self.assert_not_found_reply(result, 870010 + complete)

    def test_flagged_member_unrelated_event_signs_up(self) -> None:
        plain = self.make_event()
        user = self.member(870012, steam_account_not_found_at=timezone.now())
        self.complete_dota(user)
        with patch(ENSURE) as ensure:
            result = handle_signup_button(plain.pk, user.discordId)
        ensure.assert_not_called()
        self.assertEqual(result["action"], "signed_up", result)
        self.assertNotIn("notice", result)

    def test_deferred_call_that_needs_a_modal(self) -> None:
        user = self.member(870013)
        with patch(ENSURE) as ensure:
            result = self.press(user, deferred=True)
        ensure.assert_not_called()
        self.assertEqual(result["action"], "needs_modal_followup")
        self.assertEqual(
            result["message"],
            "Your signup needs a few more details. Press the button to continue.",
        )
        self.assertEqual(result["prefill"], {"friend_id": "870013"})
        SignupActionResponse.model_validate(result)

    def test_already_signed_up_and_closed_make_no_lookup(self) -> None:
        user = self.member(870014)
        self.complete_dota(user)
        EventSignup.objects.create(
            event=self.event_fid, user=user, status=SignupStatus.RSVP
        )
        closed = self.make_event(require_steam_id=True, state=EventState.COMPLETED)
        with patch(ENSURE) as ensure:
            already = self.press(user, deferred=True)
            shut = handle_signup_button(closed.pk, user.discordId, deferred=True)
        ensure.assert_not_called()
        self.assertEqual(already["action"], "refused")
        self.assertEqual(shut["action"], "refused")


@override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True, CACHES=LOCMEM)
class ModalSubmitFriendIdCheckTests(DiscordFriendIdBase):
    CASES = (
        (GameType.DOTA2, {"rank_status": "active"}),
        (GameType.DEADLOCK, {"deadlock_rank": "Ritualist"}),
    )

    def submit(
        self, user: CustomUser, game_type: int, values: dict
    ) -> tuple[dict, Event]:
        event = self.make_event(require_steam_id=True, game_type=game_type)
        result = handle_signup_modal_submit(
            event_id=event.pk,
            discord_user_id=user.discordId,
            game_type=game_type,
            values=values,
        )
        SignupActionResponse.model_validate(result)
        return result, event

    def test_typed_not_found(self) -> None:
        for offset, (game_type, extra) in enumerate(self.CASES):
            with self.subTest(game_type=game_type):
                fid = 871000 + offset
                user = self.member()
                with patch(ENSURE, side_effect=fake_ensure(False)):
                    result, event = self.submit(
                        user, game_type, {"friend_id": str(fid), **extra}
                    )
                self.assert_not_found_reply(result, fid)
                self.assertIsNone(self.row(user).steam_account_id)
                self.assertFalse(self.signed_up(user, event))

    def test_typed_rate_limited(self) -> None:
        for offset, (game_type, extra) in enumerate(self.CASES):
            with self.subTest(game_type=game_type):
                user = self.member()
                with patch(ENSURE, side_effect=SteamLookupRateLimited()):
                    result, event = self.submit(
                        user, game_type, {"friend_id": str(871010 + offset), **extra}
                    )
                self.assertEqual(result["action"], "error")
                self.assertEqual(
                    result["message"],
                    "Too many Friend ID checks. Try again in an hour.",
                )
                self.assertIsNone(self.row(user).steam_account_id)
                self.assertFalse(self.signed_up(user, event))

    def test_typed_unreachable_admits_unconfirmed(self) -> None:
        for offset, (game_type, extra) in enumerate(self.CASES):
            with self.subTest(game_type=game_type):
                fid = 871020 + offset
                user = self.member()
                with patch(ENSURE, side_effect=fake_ensure(None)):
                    result, event = self.submit(
                        user, game_type, {"friend_id": str(fid), **extra}
                    )
                row = self.row(user)
                self.assertEqual(row.steam_account_id, fid)
                self.assertTrue(row.steam_account_unconfirmed)
                if game_type == GameType.DOTA2:
                    self.assertEqual(result["action"], "needs_rank_details")
                    continue
                self.assertEqual(result["action"], "signed_up", result)
                self.assertEqual(result["notice"], NOTICE.format(id=fid))
                self.assertEqual(self.staff_status(user, event), "unconfirmed")

    def test_stored_not_found_without_typed_id(self) -> None:
        for offset, (game_type, extra) in enumerate(self.CASES):
            with self.subTest(game_type=game_type):
                fid = 871030 + offset
                user = self.member(fid)
                with patch(ENSURE, side_effect=fake_ensure(False)) as ensure:
                    result, event = self.submit(user, game_type, dict(extra))
                ensure.assert_called_once()
                self.assert_not_found_reply(result, fid)
                self.assertIsNotNone(self.row(user).steam_account_not_found_at)
                self.assertFalse(self.signed_up(user, event))

    def test_flagged_member_replaces_the_id(self) -> None:
        for offset, (game_type, extra) in enumerate(self.CASES):
            with self.subTest(game_type=game_type):
                user = self.member(
                    871040 + offset, steam_account_not_found_at=timezone.now()
                )
                fid = 871050 + offset
                with patch(ENSURE, side_effect=fake_ensure(True)):
                    result, _ = self.submit(
                        user, game_type, {"friend_id": str(fid), **extra}
                    )
                self.assertNotIn(result["action"], ("error", "refused"), result)
                row = self.row(user)
                self.assertEqual(row.steam_account_id, fid)
                self.assertFalse(row.steam_account_not_found)
                self.assertTrue(row.steam_account_confirmed)

    def test_undeclared_rank_still_checks_stored_id(self) -> None:
        user = self.member(871060)
        with patch(ENSURE, side_effect=fake_ensure(False)) as ensure:
            result, _ = self.submit(user, GameType.DOTA2, {})
        ensure.assert_called_once()
        self.assert_not_found_reply(result, 871060)


@override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True, CACHES=LOCMEM)
class TentativeFriendIdTests(DiscordFriendIdBase):
    def test_not_found_matches_web(self) -> None:
        event = self.make_event(require_steam_id=True)
        discord_user = self.member(872001)
        web_user = self.member(872002)
        with patch(ENSURE, side_effect=fake_ensure(False)):
            result = handle_tentative_button(event.pk, discord_user.discordId)
            self.api.force_authenticate(web_user)
            web = self.api.post(
                f"/api/events/{event.pk}/signup/",
                {"intent": "tentative", "profile": {}},
                format="json",
            )
        self.assert_not_found_reply(
            result, 872001, TENTATIVE_NOT_FOUND_MESSAGE, reentry=False
        )
        self.assertNotIn("Re-enter", result["message"])
        self.assertEqual(web.status_code, 400)
        self.assertEqual(web.json()["code"], "steam_account_not_found")
        self.assertFalse(self.signed_up(discord_user, event))
        self.assertIsNotNone(self.row(discord_user).steam_account_not_found_at)

    def test_unreachable_matches_web(self) -> None:
        event = self.make_event(require_steam_id=True)
        discord_user = self.member(872003)
        web_user = self.member(872004)
        with patch(ENSURE, side_effect=fake_ensure(None)):
            result = handle_tentative_button(event.pk, discord_user.discordId)
            self.api.force_authenticate(web_user)
            web = self.api.post(
                f"/api/events/{event.pk}/signup/",
                {"intent": "tentative", "profile": {}},
                format="json",
            )
        self.assertEqual(result["action"], "tentative", result)
        self.assertEqual(result["notice"], NOTICE.format(id=872003))
        SignupActionResponse.model_validate(result)
        self.assertEqual(web.status_code, 201, web.content)
        self.assertEqual(web.json()["friend_id_notice"], NOTICE.format(id=872004))
        self.assertEqual(self.staff_status(discord_user, event), "unconfirmed")
        self.assertEqual(self.staff_status(web_user, event), "unconfirmed")

    def test_already_tentative_makes_no_lookup(self) -> None:
        event = self.make_event(require_steam_id=True)
        user = self.member(872005)
        EventSignup.objects.create(
            event=event, user=user, status=SignupStatus.TENTATIVE
        )
        with patch(ENSURE) as ensure:
            result = handle_tentative_button(event.pk, user.discordId)
        ensure.assert_not_called()
        self.assertEqual(result["action"], "already_tentative")


@override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True, CACHES=LOCMEM)
class RankFlowNoticeTests(DiscordFriendIdBase):
    def test_direct_signup_carries_notice(self) -> None:
        event = self.make_event(require_steam_id=True)
        user = self.member(873001, steam_account_lookup_failed_at=timezone.now())
        result = _direct_signup(event, user)
        self.assertEqual(result["notice"], NOTICE.format(id=873001))
        self.assertEqual(self.staff_status(user, event), "unconfirmed")

    def test_rank_medal_select_carries_notice(self) -> None:
        event = self.make_event(require_steam_id=True)
        user = self.member(873002, steam_account_lookup_failed_at=timezone.now())
        PlayerDotaProfile.objects.create(
            org_user=resolve_or_create_org_user(user, self.org),
            rank_status="active",
            pos_1=True,
        )
        result = handle_rank_medal_select(event.pk, user.discordId, "Legend")
        self.assertEqual(result["action"], "signed_up", result)
        self.assertEqual(result["notice"], NOTICE.format(id=873002))

    def test_rank_medal_select_refuses_an_id_flagged_since_the_modal(self) -> None:
        event = self.make_event(require_steam_id=True)
        user = self.member(873004, steam_account_not_found_at=timezone.now())
        PlayerDotaProfile.objects.create(
            org_user=resolve_or_create_org_user(user, self.org),
            rank_status="active",
            pos_1=True,
        )
        result = handle_rank_medal_select(event.pk, user.discordId, "Legend")
        self.assertEqual(result["action"], "refused", result)
        self.assertEqual(
            [reason["code"] for reason in result["reasons"]],
            ["steam_account_not_found"],
        )
        self.assertFalse(self.signed_up(user, event))

    def test_flagged_member_reentering_the_same_id_signs_up(self) -> None:
        user = self.member(873005, steam_account_not_found_at=timezone.now())
        event = self.make_event(require_steam_id=True, game_type=GameType.DEADLOCK)
        with patch(ENSURE, side_effect=fake_ensure(True)):
            result = handle_signup_modal_submit(
                event_id=event.pk,
                discord_user_id=user.discordId,
                game_type=GameType.DEADLOCK,
                values={"friend_id": "873005", "deadlock_rank": "Ritualist"},
            )
        self.assertEqual(result["action"], "signed_up", result)
        self.assertTrue(self.signed_up(user, event))

    def test_no_notice_when_event_needs_no_friend_id(self) -> None:
        user = self.member(873003, steam_account_lookup_failed_at=timezone.now())
        self.assertNotIn("notice", _direct_signup(self.make_event(), user))


class ModalConfigFriendIdRequirementTests(EventTestCase):
    def test_profile_complete_requires_friend_id(self) -> None:
        event = self.make_event(require_profile_complete=True)
        self.assertTrue(DefaultHandler().modal_config(event).require_steam_id)
        self.assertTrue(DotaModalConfig.from_event(event).require_steam_id)
        self.assertTrue(DeadlockHandler().modal_config(event).require_steam_id)

    def test_no_requirement(self) -> None:
        event = self.make_event()
        for config in (
            DefaultHandler().modal_config(event),
            DotaHandler().modal_config(event),
            DeadlockHandler().modal_config(event),
        ):
            self.assertFalse(config.require_steam_id)


class SignupActionResponseShapeTests(SimpleTestCase):
    def test_new_shapes(self) -> None:
        SignupActionResponse.model_validate({"action": "confirm_signup"})
        SignupActionResponse.model_validate(
            {
                "action": "refused",
                "message": "m",
                "game_type": GameType.DOTA2,
                "prefill": {"friend_id": ""},
                "modal_config": {"kind": "dota", "require_steam_id": True},
            }
        )
        parsed = SignupActionResponse.model_validate(
            {"action": "signed_up", "status": "approved", "notice": "n"}
        )
        self.assertEqual(parsed.notice, "n")

    def test_unknown_keys_forbidden(self) -> None:
        with self.assertRaises(PydanticValidationError):
            SignupActionResponse.model_validate({"action": "x", "bogus": 1})


EXISTS: dict[str, Any] = {"response": {"players": [{"steamid": "x"}]}}
MISSING: dict[str, Any] = {"response": {"players": []}}


@override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True, CACHES=LOCMEM)
class DiscordFriendIdTransportTests(TransactionTestCase):
    def setUp(self) -> None:
        cache.clear()
        self.owner = CustomUser.objects.create(username="dft-owner")
        self.org = Organization.objects.create(name="DFT Org", owner=self.owner)
        self.user = CustomUser.objects.create(
            username="dft-user",
            discordId="100000000000000888",
            steam_account_id=874001,
            positions=PositionsModel.objects.create(),
        )
        self.org_user = OrgUser.objects.create(user=self.user, organization=self.org)
        log_patcher = patch.object(account_lookup, "log")
        self.lookup_log = log_patcher.start()
        self.addCleanup(log_patcher.stop)
        fetch_patcher = patch.object(account_lookup, "_fetch", return_value=EXISTS)
        self.fetch = fetch_patcher.start()
        self.addCleanup(fetch_patcher.stop)

    def event(self, game_type: int = GameType.DOTA2) -> Event:
        return Event.objects.create(
            organization=self.org,
            name=f"DFT Event {Event.objects.count()}",
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            created_by=self.owner,
            auto_approve=True,
            game_type=game_type,
            require_steam_id=True,
        )

    def complete_dota(self) -> None:
        PlayerDotaProfile.objects.create(
            org_user=self.org_user,
            rank_status="active",
            rank_declared_at=timezone.now(),
            rank_medal="Legend",
            pos_1=True,
        )

    def logged_events(self) -> list[str]:
        return [
            c.args[0]
            for level in ("error", "warning", "info", "debug")
            for c in getattr(self.lookup_log, level).call_args_list
        ]

    def assert_not_in_atomic(self) -> None:
        self.assertNotIn("steam_account_lookup_in_atomic", self.logged_events())

    def test_button_confirm_then_deferred_one_fetch(self) -> None:
        self.complete_dota()
        event = self.event()
        first = handle_signup_button(event.pk, self.user.discordId)
        self.assertEqual(first, {"action": "confirm_signup"})
        self.assertEqual(self.fetch.call_count, 0)
        second = handle_signup_button(event.pk, self.user.discordId, deferred=True)
        self.assertEqual(second["action"], "signed_up", second)
        self.fetch.assert_called_once()
        self.assert_not_in_atomic()

    def test_needs_modal_then_submit_one_fetch(self) -> None:
        event = self.event()
        first = handle_signup_button(event.pk, self.user.discordId)
        self.assertEqual(first["action"], "needs_modal")
        self.assertEqual(self.fetch.call_count, 0)
        result = handle_signup_modal_submit(
            event_id=event.pk,
            discord_user_id=self.user.discordId,
            game_type=GameType.DOTA2,
            values={"rank_status": "active"},
        )
        self.assertEqual(result["action"], "needs_rank_details", result)
        self.fetch.assert_called_once()
        self.assert_not_in_atomic()

    def test_new_id_global_budget_exhausted_signs_up_unconfirmed(self) -> None:
        self.user.steam_account_id = None
        self.user.save()
        event = self.event(GameType.DEADLOCK)
        with patch.object(account_lookup, "GLOBAL_LOOKUP_LIMIT", 0):
            result = handle_signup_modal_submit(
                event_id=event.pk,
                discord_user_id=self.user.discordId,
                game_type=GameType.DEADLOCK,
                values={"friend_id": "874002", "deadlock_rank": "Ritualist"},
            )
        self.assertEqual(result["action"], "signed_up", result)
        self.assertEqual(result["notice"], NOTICE.format(id=874002))
        self.assertEqual(self.fetch.call_count, 0)
        row = CustomUser.objects.nocache().get(pk=self.user.pk)
        self.assertEqual(row.steam_account_id, 874002)
        self.assertIsNotNone(row.steam_account_lookup_failed_at)

    def test_flagged_button_no_fetch(self) -> None:
        self.user.steam_account_not_found_at = timezone.now()
        self.user.save()
        result = handle_signup_button(self.event().pk, self.user.discordId)
        self.assertEqual(result["action"], "refused")
        self.assertEqual(self.fetch.call_count, 0)

    def test_deferred_not_found_one_fetch(self) -> None:
        self.complete_dota()
        self.fetch.return_value = MISSING
        result = handle_signup_button(
            self.event().pk, self.user.discordId, deferred=True
        )
        self.assertEqual(result["action"], "refused")
        self.assertEqual(result["prefill"], {"friend_id": ""})
        self.fetch.assert_called_once()

    def test_deferred_budget_exhausted_unreachable_uncharged(self) -> None:
        self.complete_dota()
        self.fetch.return_value = None
        budget = user_budget_key(self.user.pk)
        cache.set(budget, USER_LOOKUP_LIMIT + 2, 3600)
        result = handle_signup_button(
            self.event().pk, self.user.discordId, deferred=True
        )
        self.assertEqual(result["action"], "signed_up", result)
        self.assertEqual(result["notice"], NOTICE.format(id=874001))
        self.fetch.assert_called_once()
        self.assertEqual(cache.get(budget), USER_LOOKUP_LIMIT + 2)
        row = CustomUser.objects.nocache().get(pk=self.user.pk)
        self.assertIsNotNone(row.steam_account_lookup_failed_at)

    def test_already_signed_up_and_closed_no_fetch(self) -> None:
        self.complete_dota()
        event = self.event()
        EventSignup.objects.create(
            event=event, user=self.user, status=SignupStatus.RSVP
        )
        closed = self.event()
        closed.state = EventState.COMPLETED
        closed.save()
        handle_signup_button(event.pk, self.user.discordId, deferred=True)
        handle_signup_button(closed.pk, self.user.discordId, deferred=True)
        self.assertEqual(self.fetch.call_count, 0)

    def test_tentative_one_fetch_outside_atomic(self) -> None:
        result = handle_tentative_button(self.event().pk, self.user.discordId)
        self.assertEqual(result["action"], "tentative", result)
        self.fetch.assert_called_once()
        self.assert_not_in_atomic()

    def test_modal_typed_id_one_fetch_outside_atomic(self) -> None:
        self.user.steam_account_id = None
        self.user.save()
        result = handle_signup_modal_submit(
            event_id=self.event(GameType.DEADLOCK).pk,
            discord_user_id=self.user.discordId,
            game_type=GameType.DEADLOCK,
            values={"friend_id": "874002", "deadlock_rank": "Ritualist"},
        )
        self.assertEqual(result["action"], "signed_up", result)
        self.fetch.assert_called_once()
        self.assert_not_in_atomic()
