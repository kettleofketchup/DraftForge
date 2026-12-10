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
from discordbot.schemas import DMClaimBody, ReactionResponse

MOD = "discordbot.gateway_dm"
LOG = "discordbot.reaction_friend_id.log"
USER_ID = 4321
EVENT_ID = 17
NOT_FOUND_MESSAGE = (
    'Steam has no account with Friend ID 880001. Press "Re-enter Friend ID".'
)
NOT_FOUND_PAYLOAD = {
    "success": False,
    "detail": "signup_refused",
    "action": "refused",
    "event_id": EVENT_ID,
    "event": {"event_id": EVENT_ID, "title": "Inhouse", "url": "https://x/e/17"},
    "reasons": [
        {
            "code": "steam_account_not_found",
            "severity": "block",
            "rule": "steam-account-exists",
            "message": NOT_FOUND_MESSAGE,
            "fixes": [],
            "params": {"account_id": 880001},
        }
    ],
    "message": NOT_FOUND_MESSAGE,
    "game_type": 1,
    "prefill": {"friend_id": ""},
    "modal_config": {"kind": "default", "require_steam_id": True},
    "notice": None,
}
NOT_FOUND = ReactionResponse.model_validate(NOT_FOUND_PAYLOAD)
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
        self.assertIsNone(kwargs["content"])
        self.assertIn(NOT_FOUND_MESSAGE, kwargs["embed"].fields[0].value)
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
            handled = await dm_reaction_friend_id_result(
                member,
                ReactionResponse(
                    success=True, detail="approved", event_id=EVENT_ID, notice=notice
                ),
            )
        self.assertFalse(handled)
        kwargs = member.create_dm.return_value.send.await_args.kwargs
        self.assertEqual(kwargs["content"], f"⚠️ {notice}")
        self.assertIsNone(kwargs["view"])
        self.assertEqual(claim.call_args.args[0].context, {"result": "unconfirmed"})

    async def test_no_dm_without_notice_or_not_found(self) -> None:
        member = _member()
        for result in (
            {"success": True, "detail": "approved", "notice": None},
            {"success": False, "detail": "signup_refused", "action": "refused"},
            {"success": False, "detail": "not_event_message"},
            {**NOT_FOUND_PAYLOAD, "modal_config": None},
        ):
            with self.subTest(result=result), _ledger() as claim:
                handled = await dm_reaction_friend_id_result(
                    member, ReactionResponse.model_validate(result)
                )
                claim.assert_not_called()
                self.assertFalse(handled)
        member.create_dm.assert_not_awaited()

    async def test_missing_member_is_logged_not_sent(self) -> None:
        with _ledger() as claim, patch(LOG) as log:
            handled = await dm_reaction_friend_id_result(None, NOT_FOUND)
        claim.assert_not_called()
        self.assertFalse(handled)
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
        resp.json.return_value = {**NOT_FOUND_PAYLOAD, "unknown": 1}
        with patch.object(bot_actions.transport, "post", return_value=resp):
            result = bot_actions.reaction_signup(
                discord_message_id="1", discord_user_id="2", attempt_id="a"
            )
        for key in ("detail", "event_id", "message", "game_type", "prefill"):
            self.assertEqual(getattr(result, key), NOT_FOUND_PAYLOAD[key])
        self.assertEqual(result.modal_config, NOT_FOUND_PAYLOAD["modal_config"])
        self.assertEqual(result.reasons[0].code, "steam_account_not_found")


class ReactionHandlerWiringTests(IsolatedAsyncioTestCase):
    async def _react(
        self, result: ReactionResponse, *, handled: bool
    ) -> tuple[AsyncMock, MagicMock]:
        from discordbot import bot as bot_module

        client = MagicMock()
        client.user.id = 1
        client._send_reaction_feedback = AsyncMock()
        payload = MagicMock()
        payload.user_id = USER_ID
        payload.message_id = 99
        payload.emoji = "✅"
        payload.member = _member()
        with (
            patch.object(bot_module, "reaction_signup", return_value=result),
            patch.object(
                bot_module,
                "dm_reaction_friend_id_result",
                new_callable=AsyncMock,
                return_value=handled,
            ) as dm,
        ):
            await bot_module.KettleBot.on_raw_reaction_add(client, payload)
        dm.assert_awaited_once_with(payload.member, result)
        return dm, client._send_reaction_feedback

    async def test_not_found_reaction_skips_generic_feedback(self) -> None:
        _, feedback = await self._react(NOT_FOUND, handled=True)
        feedback.assert_not_awaited()

    async def test_success_reaction_also_gets_generic_feedback(self) -> None:
        _, feedback = await self._react(
            ReactionResponse(success=True, detail="approved", notice="n"),
            handled=False,
        )
        feedback.assert_awaited_once()
