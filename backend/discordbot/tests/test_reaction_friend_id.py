"""Reaction signup: the Friend ID DM sent through the gateway ledger."""

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from typing import Any
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from django.test import SimpleTestCase

from discordbot import gateway_dm
from discordbot.components.base import FriendIdReentryButton, FriendIdReentryView
from discordbot.dm_ledger import ClaimResult
from discordbot.internal_client import bot_actions
from discordbot.models import DMStatus
from discordbot.reaction_friend_id import dm_reaction_friend_id_result
from discordbot.schemas import DMClaimBody

MOD = "discordbot.gateway_dm"
LOG = "discordbot.reaction_friend_id.log"
USER_ID = 4321
EVENT_ID = 17
NOT_FOUND = {
    "success": False,
    "detail": "steam_account_not_found",
    "event_id": EVENT_ID,
    "message": "Steam has no account with Friend ID 880001. Press **Re-enter Friend ID**.",
    "game_type": 1,
    "prefill": {"friend_id": ""},
    "modal_config": {"game": "dota2", "require_steam_id": True},
    "notice": None,
}
GRANTED = ClaimResult(
    id=51, granted=True, status=DMStatus.PENDING, attempts=1, created=True
)


def _member() -> MagicMock:
    member = MagicMock(spec=discord.Member)
    member.id = USER_ID
    channel = MagicMock()
    channel.id = 600
    channel.send = AsyncMock(return_value=MagicMock(id=700))
    member.create_dm = AsyncMock(return_value=channel)
    return member


def _forbidden() -> discord.Forbidden:
    response = MagicMock(status=403, reason="Forbidden")
    return discord.Forbidden(
        response, {"code": 50007, "message": "Cannot send messages to this user"}
    )


@contextmanager
def _ledger() -> Iterator[MagicMock]:
    with ExitStack() as stack:
        claim = stack.enter_context(patch(f"{MOD}.claim_dm", return_value=GRANTED))
        stack.enter_context(patch(f"{MOD}.mark_dm_sending", return_value=True))
        stack.enter_context(patch(f"{MOD}.finalize_dm", return_value=True))
        yield claim


class ReactionFriendIdDMTests(IsolatedAsyncioTestCase):
    async def test_not_found_dms_reentry_view(self) -> None:
        member = _member()
        with _ledger() as claim:
            await dm_reaction_friend_id_result(member, NOT_FOUND)
        send = member.create_dm.return_value.send
        send.assert_awaited_once()
        kwargs = send.await_args.kwargs
        self.assertTrue(kwargs["content"].startswith("❌ Steam has no account"))
        view = kwargs["view"]
        self.assertIsInstance(view, FriendIdReentryView)
        button = view.children[0]
        self.assertIsInstance(button, FriendIdReentryButton)
        self.assertEqual(button.custom_id, f"signup_friend_id_retry:{EVENT_ID}")
        self.assertEqual(button.prefill, {"friend_id": ""})
        self.assertEqual(view.message, send.return_value)
        body: DMClaimBody = claim.call_args.args[0]
        self.assertEqual(body.kind, "friend_id_check")
        self.assertEqual(body.context, {"result": "not_found"})
        self.assertEqual((body.subject_type, body.subject_id), ("event", EVENT_ID))
        self.assertTrue(body.has_components)
        self.assertTrue(
            body.idempotency_key.startswith(
                f"friend_id_check:event:{EVENT_ID}:discord:{USER_ID}:req:"
            )
        )
        self.assertNotIn("880001", body.idempotency_key)

    async def test_each_reaction_gets_its_own_key(self) -> None:
        with _ledger() as claim:
            await dm_reaction_friend_id_result(_member(), NOT_FOUND)
            await dm_reaction_friend_id_result(_member(), NOT_FOUND)
        keys = {c.args[0].idempotency_key for c in claim.call_args_list}
        tokens = {c.args[0].claim_token for c in claim.call_args_list}
        self.assertEqual((len(keys), len(tokens)), (2, 2))

    async def test_forbidden_logs_and_posts_nothing_publicly(self) -> None:
        member = _member()
        member.create_dm.return_value.send = AsyncMock(side_effect=_forbidden())
        with _ledger(), patch(LOG) as log:
            await dm_reaction_friend_id_result(member, NOT_FOUND)
        log.warning.assert_called_once()
        self.assertEqual(log.warning.call_args.args[0], "reaction_friend_id_dm_failed")
        self.assertEqual(log.warning.call_args.kwargs["dm_outcome"], "forbidden")
        member.send.assert_not_called()

    async def test_success_with_notice_dms_notice(self) -> None:
        member = _member()
        notice = "Steam couldn't be reached to confirm your Friend ID 880001."
        with _ledger() as claim:
            await dm_reaction_friend_id_result(
                member,
                {
                    "success": True,
                    "detail": "approved",
                    "event_id": EVENT_ID,
                    "notice": notice,
                },
            )
        kwargs = member.create_dm.return_value.send.await_args.kwargs
        self.assertEqual(kwargs["content"], f"⚠️ {notice}")
        self.assertIsNone(kwargs["view"])
        self.assertEqual(claim.call_args.args[0].context, {"result": "unconfirmed"})

    async def test_no_dm_without_notice_or_not_found(self) -> None:
        member = _member()
        for result in (
            {"success": True, "detail": "approved", "notice": None},
            {"success": False, "detail": "already_signed_up"},
            {"success": False, "detail": "not_event_message"},
        ):
            with self.subTest(result=result), _ledger() as claim:
                await dm_reaction_friend_id_result(member, result)
                claim.assert_not_called()
        member.create_dm.assert_not_awaited()

    async def test_missing_member_is_logged_not_sent(self) -> None:
        with _ledger() as claim, patch(LOG) as log:
            await dm_reaction_friend_id_result(None, NOT_FOUND)
        claim.assert_not_called()
        self.assertEqual(log.warning.call_args.args[0], "reaction_friend_id_dm_skipped")

    async def test_dm_send_flags_gateway_choke_point(self) -> None:
        member = _member()
        seen: list[bool] = []

        async def _record(*_a: Any, **_kw: Any) -> MagicMock:
            seen.append(gateway_dm._IN_GATEWAY_DM.get())
            return MagicMock(id=1)

        member.create_dm.return_value.send = _record
        with _ledger():
            await dm_reaction_friend_id_result(member, NOT_FOUND)
        self.assertEqual(seen, [True])


class ReactionClientPayloadTests(SimpleTestCase):
    def test_reaction_signup_keeps_reentry_payload(self) -> None:
        resp = MagicMock(ok=True)
        resp.json.return_value = {**NOT_FOUND, "unknown": 1}
        with patch.object(bot_actions.transport, "post", return_value=resp):
            result = bot_actions.reaction_signup(
                discord_message_id="1", discord_user_id="2"
            )
        for key in (
            "detail",
            "event_id",
            "message",
            "game_type",
            "prefill",
            "modal_config",
        ):
            self.assertEqual(result[key], NOT_FOUND[key])
        self.assertNotIn("unknown", result)


class ReactionHandlerWiringTests(IsolatedAsyncioTestCase):
    async def _react(self, result: dict[str, Any]) -> AsyncMock:
        from discordbot import bot as bot_module

        client = MagicMock()
        client.user.id = 1
        payload = MagicMock()
        payload.user_id = USER_ID
        payload.message_id = 99
        payload.emoji = "✅"
        payload.member = _member()
        with (
            patch.object(bot_module, "reaction_signup", return_value=result),
            patch.object(
                bot_module, "dm_reaction_friend_id_result", new_callable=AsyncMock
            ) as dm,
        ):
            await bot_module.KettleBot.on_raw_reaction_add(client, payload)
        dm.assert_awaited_once_with(payload.member, result)
        return dm

    async def test_not_found_reaction_dms_member(self) -> None:
        await self._react(NOT_FOUND)

    async def test_success_reaction_hands_result_to_dm(self) -> None:
        await self._react({"success": True, "detail": "approved", "notice": "n"})
