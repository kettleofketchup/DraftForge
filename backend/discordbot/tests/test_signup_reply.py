from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock
from unittest.mock import patch as mock_patch

import discord

from discordbot.components.base import (
    FriendIdReentryView,
    SignupButton,
    friend_id_reentry_view,
    offers_friend_id_reentry,
    send_modal_followup,
)
from discordbot.signup_responses import with_notice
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
        self.assertIn("Your RSVP is pending staff approval", text)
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
                "discordbot.signup_responses.respond_to_signup_user",
                new_callable=AsyncMock,
            ) as respond,
            mock_patch(
                "discordbot.components.base.discord_log_context", _fake_log_context
            ),
        ):
            await SignupButton(1).callback(interaction)
        self.assertIn(label, respond.await_args.kwargs["content"])


NOTICE = "Steam couldn't be reached to confirm your Friend ID 880001."
NOT_FOUND_MESSAGE = "Steam has no account with Friend ID 880001."
NOT_FOUND = {
    "action": "refused",
    "message": NOT_FOUND_MESSAGE,
    "event_id": 5,
    "reasons": [
        {
            "code": "steam_account_not_found",
            "severity": "block",
            "rule": "steam-account-exists",
            "message": NOT_FOUND_MESSAGE,
            "fix": None,
            "fixes": [],
            "params": {"account_id": 880001},
        }
    ],
    "game_type": 1,
    "prefill": {"friend_id": ""},
    "modal_config": {"kind": "default", "require_steam_id": True},
}
FOLLOWUP = {
    "action": "needs_modal_followup",
    "message": "Your signup needs a few more details.",
    "game_type": 1,
    "prefill": {"friend_id": "880001"},
    "modal_config": {"kind": "default", "require_steam_id": True},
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

        respond = AsyncMock()
        with (
            mock_patch(
                "discordbot.components.base.signup_button", side_effect=backend
            ) as client,
            mock_patch("discordbot.components.base.respond_to_signup_user", respond),
            mock_patch("discordbot.signup_responses.respond_to_signup_user", respond),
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

    async def test_confirm_then_not_found_refuses_with_reentry(self) -> None:
        _, _, respond, _ = await self._click(
            [{"action": "confirm_signup"}, dict(NOT_FOUND)]
        )
        kwargs = respond.await_args.kwargs
        self.assertEqual(kwargs["result"], "refused")
        self.assertIn(NOT_FOUND_MESSAGE, kwargs["embed"].fields[0].value)
        self.assertIsInstance(kwargs["view"], FriendIdReentryView)
        self.assertEqual(kwargs["view"].children[0].label, "Re-enter Friend ID")

    async def test_confirm_then_error_uses_followup(self) -> None:
        interaction, _, _, _ = await self._click(
            [{"action": "confirm_signup"}, {"action": "error", "message": "closed"}]
        )
        interaction.followup.send.assert_awaited_once_with("❌ closed", ephemeral=True)

    async def test_flagged_member_gets_reentry_refusal(self) -> None:
        interaction, client, respond, _ = await self._click([dict(NOT_FOUND)])
        client.assert_called_once()
        interaction.response.send_message.assert_not_awaited()
        self.assertIsInstance(respond.await_args.kwargs["view"], FriendIdReentryView)

    async def test_needs_modal_followup_offers_button(self) -> None:
        interaction, _, respond, _ = await self._click(
            [{"action": "confirm_signup"}, dict(FOLLOWUP)]
        )
        respond.assert_not_awaited()
        kwargs = interaction.followup.send.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        self.assertIsInstance(kwargs["view"], FriendIdReentryView)

    async def test_direct_signup_reply_carries_notice(self) -> None:
        _, _, respond, _ = await self._click(
            [{"action": "signed_up", "status": "approved", "notice": NOTICE}]
        )
        self.assertIn(NOTICE, respond.await_args.kwargs["content"])


class FriendIdReentryViewTests(IsolatedAsyncioTestCase):
    def test_offered_only_for_main_not_found_refusal(self) -> None:
        self.assertTrue(offers_friend_id_reentry(NOT_FOUND))
        self.assertFalse(offers_friend_id_reentry({**NOT_FOUND, "modal_config": None}))
        other = {**NOT_FOUND["reasons"][0], "code": "below_min_mmr"}  # type: ignore[index]
        self.assertFalse(offers_friend_id_reentry({**NOT_FOUND, "reasons": [other]}))

    async def test_view_has_button_then_links(self) -> None:
        links = discord.ui.View()
        for url in ("https://example.com/a", "https://example.com/b"):
            links.add_item(
                discord.ui.Button(style=discord.ButtonStyle.link, url=url, label="x")
            )
        view = friend_id_reentry_view(NOT_FOUND, 5, links)
        self.assertEqual(view.timeout, 300)
        self.assertEqual(view.children[0].custom_id, "signup_friend_id_retry:5")
        self.assertEqual(len(view.children), 3)

    async def test_followup_after_defer_uses_followup(self) -> None:
        interaction = _interaction()
        interaction.response.is_done.return_value = True
        await send_modal_followup(interaction, FOLLOWUP, event_id=5)
        kwargs = interaction.followup.send.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        self.assertEqual(
            kwargs["view"].children[0].custom_id, "signup_friend_id_retry:5"
        )
        interaction.response.send_message.assert_not_awaited()

    async def test_followup_without_defer_uses_response(self) -> None:
        interaction = _interaction()
        await send_modal_followup(interaction, FOLLOWUP, event_id=5)
        kwargs = interaction.response.send_message.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        self.assertEqual(
            kwargs["view"].children[0].custom_id, "signup_friend_id_retry:5"
        )
        self.assertEqual(kwargs["view"].children[0].label, "Continue signup")

    async def test_not_found_refusal_button_label(self) -> None:
        view = friend_id_reentry_view(NOT_FOUND, 5)
        self.assertEqual(view.children[0].label, "Re-enter Friend ID")
