from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock
from unittest.mock import patch as mock_patch

from discordbot.components.base import (
    FriendIdReentryView,
    SignupButton,
    send_friend_id_not_found,
    with_notice,
)
from events.discord._shared import _direct_signup
from events.eligibility import UNMET_LABELS, Unmet
from events.schemas import SignupActionResponse, signed_up_text
from events.tests.base import EventTestCase


@asynccontextmanager
async def _fake_log_context(
    *_args: object, **_kwargs: object
) -> AsyncIterator[MagicMock]:
    yield MagicMock()


class DirectSignupLabelsTests(EventTestCase):
    @mock_patch("events.discord.notify_signup_changed")
    def test_pending_signup_returns_labels(self, _notify: MagicMock) -> None:
        ev = self.make_event(min_mmr=3000)
        result = _direct_signup(ev, self.make_user())
        self.assertEqual(result["status"], "pending_approval")
        self.assertEqual(
            result["unmet_labels"], [UNMET_LABELS[Unmet.DOTA_RANK_UNDECLARED]]
        )
        SignupActionResponse.model_validate(result)

    @mock_patch("events.discord.notify_signup_changed")
    def test_approved_signup_has_no_labels(self, _notify: MagicMock) -> None:
        result = _direct_signup(self.make_event(), self.make_user())
        self.assertIsNone(result.get("unmet_labels"))


class SignedUpTextTests(IsolatedAsyncioTestCase):
    def test_lists_labels_when_pending(self) -> None:
        text = signed_up_text("pending_approval", ["Rank not declared"])
        self.assertIn("pending_approval", text)
        self.assertIn("Rank not declared", text)

    def test_plain_without_labels(self) -> None:
        self.assertNotIn("\n", signed_up_text("approved", None))

    async def test_discord_pending_reply_lists_labels(self) -> None:
        label = UNMET_LABELS[Unmet.DOTA_RANK_UNDECLARED]
        interaction = MagicMock()
        interaction.user.id = 7
        interaction.user.name = "alice"
        with (
            mock_patch(
                "discordbot.components.base.signup_button",
                return_value={
                    "action": "signed_up",
                    "status": "pending_approval",
                    "unmet_labels": [label],
                },
            ),
            mock_patch(
                "discordbot.components.base.respond_to_signup_user",
                new_callable=AsyncMock,
            ) as respond,
            mock_patch(
                "discordbot.components.base.discord_log_context", _fake_log_context
            ),
        ):
            await SignupButton(1).callback(interaction)
        self.assertIn(label, respond.await_args.kwargs["content"])


NOTICE = "Steam couldn't be reached to confirm your Friend ID 880001."
NOT_FOUND = {
    "action": "friend_id_not_found",
    "message": "Steam has no account with Friend ID 880001.",
    "game_type": 1,
    "prefill": {"friend_id": ""},
    "modal_config": {"game": "dota2", "require_steam_id": True},
}


def _interaction() -> MagicMock:
    interaction = MagicMock()
    interaction.user.id = 7
    interaction.user.name = "alice"
    interaction.response.is_done = MagicMock(return_value=False)

    async def _defer(*_args: object, **_kwargs: object) -> None:
        interaction.response.is_done.return_value = True

    interaction.response.defer = AsyncMock(side_effect=_defer)
    interaction.response.send_message = AsyncMock()
    interaction.followup.send = AsyncMock()
    return interaction


class WithNoticeTests(IsolatedAsyncioTestCase):
    def test_appends_warning_line(self) -> None:
        self.assertEqual(with_notice("ok", "careful"), "ok\n⚠️ careful")

    def test_no_notice_keeps_text(self) -> None:
        self.assertEqual(with_notice("ok", None), "ok")
        self.assertEqual(with_notice("ok", ""), "ok")


class SignupButtonFriendIdTests(IsolatedAsyncioTestCase):
    async def _click(
        self, results: list[dict[str, object]]
    ) -> tuple[MagicMock, MagicMock, AsyncMock, list[bool]]:
        interaction = _interaction()
        deferred_at_call: list[bool] = []

        def backend(**_kwargs: object) -> dict[str, object]:
            deferred_at_call.append(interaction.response.is_done())
            return results.pop(0)

        with (
            mock_patch(
                "discordbot.components.base.signup_button", side_effect=backend
            ) as client,
            mock_patch(
                "discordbot.components.base.respond_to_signup_user",
                new_callable=AsyncMock,
            ) as respond,
            mock_patch(
                "discordbot.components.base.discord_log_context", _fake_log_context
            ),
        ):
            await SignupButton(1).callback(interaction)
        return interaction, client, respond, deferred_at_call

    async def test_confirm_signup_defers_then_calls_deferred(self) -> None:
        interaction, client, respond, deferred_at_call = await self._click(
            [
                {"action": "confirm_signup"},
                {"action": "signed_up", "status": "approved", "notice": NOTICE},
            ]
        )
        interaction.response.defer.assert_awaited_once_with(
            ephemeral=True, thinking=True
        )
        self.assertEqual(deferred_at_call, [False, True])
        self.assertNotIn("deferred", client.call_args_list[0].kwargs)
        self.assertTrue(client.call_args_list[1].kwargs["deferred"])
        content = respond.await_args.kwargs["content"]
        self.assertTrue(content.endswith(f"\n⚠️ {NOTICE}"))

    async def test_confirm_then_not_found_uses_followup_view(self) -> None:
        interaction, _, respond, _ = await self._click(
            [{"action": "confirm_signup"}, dict(NOT_FOUND)]
        )
        respond.assert_not_awaited()
        interaction.response.send_message.assert_not_awaited()
        interaction.followup.send.assert_awaited_once()
        args, kwargs = interaction.followup.send.await_args
        self.assertEqual(args[0], f"❌ {NOT_FOUND['message']}")
        self.assertTrue(kwargs["ephemeral"])
        self.assertIsInstance(kwargs["view"], FriendIdReentryView)

    async def test_confirm_then_error_uses_followup(self) -> None:
        interaction, _, _, _ = await self._click(
            [{"action": "confirm_signup"}, {"action": "error", "message": "closed"}]
        )
        interaction.followup.send.assert_awaited_once_with("❌ closed", ephemeral=True)

    async def test_flagged_member_gets_view_without_defer(self) -> None:
        interaction, client, _, _ = await self._click([dict(NOT_FOUND)])
        client.assert_called_once()
        interaction.response.defer.assert_not_awaited()
        interaction.response.send_message.assert_awaited_once()
        args, kwargs = interaction.response.send_message.await_args
        self.assertEqual(args[0], f"❌ {NOT_FOUND['message']}")
        self.assertTrue(kwargs["ephemeral"])
        self.assertIsInstance(kwargs["view"], FriendIdReentryView)

    async def test_direct_signup_reply_carries_notice(self) -> None:
        _, _, respond, _ = await self._click(
            [{"action": "signed_up", "status": "approved", "notice": NOTICE}]
        )
        self.assertIn(NOTICE, respond.await_args.kwargs["content"])


class SendFriendIdNotFoundTests(IsolatedAsyncioTestCase):
    async def test_after_defer_uses_followup_and_keeps_message(self) -> None:
        interaction = _interaction()
        interaction.response.is_done.return_value = True
        await send_friend_id_not_found(interaction, NOT_FOUND, event_id=5)
        kwargs = interaction.followup.send.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        self.assertTrue(kwargs["wait"])
        view = kwargs["view"]
        self.assertEqual(view.message, interaction.followup.send.return_value)
        self.assertEqual(view.timeout, 300)
        self.assertEqual(view.children[0].custom_id, "signup_friend_id_retry:5")
        self.assertEqual(view.children[0].label, "Re-enter Friend ID")
        interaction.response.send_message.assert_not_awaited()

    async def test_without_defer_uses_response(self) -> None:
        interaction = _interaction()
        await send_friend_id_not_found(interaction, NOT_FOUND, event_id=5)
        kwargs = interaction.response.send_message.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        self.assertIs(kwargs["view"].origin, interaction)
        interaction.followup.send.assert_not_awaited()

    async def test_missing_prefill_forces_empty_friend_id(self) -> None:
        interaction = _interaction()
        await send_friend_id_not_found(
            interaction, {**NOT_FOUND, "prefill": None}, event_id=5
        )
        button = interaction.response.send_message.await_args.kwargs["view"].children[0]
        self.assertEqual(button.prefill, {"friend_id": ""})
