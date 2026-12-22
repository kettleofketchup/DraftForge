"""The signup post's member picker: UserSelect request and reply (#507)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from django.test import SimpleTestCase, override_settings

from discordbot.components import base
from discordbot.components.base import (
    OnBehalfButton,
    OnBehalfMemberSelect,
    OnBehalfPickerView,
)
from discordbot.internal_client import signup_actions
from discordbot.schemas import OnBehalfSignupRequest
from notifications.signup_replies import on_behalf_reply

GUILD = 876543210987654321
EVENT = {
    "event_id": 5,
    "title": "Friday Inhouse",
    "url": "https://site.example/events/5",
}


def _role(role_id: int, *, default: bool = False) -> MagicMock:
    role = MagicMock()
    role.id = role_id
    role.is_default.return_value = default
    return role


def _member(user_id: int, *role_ids: int) -> MagicMock:
    member = MagicMock(spec=discord.Member)
    member.id = user_id
    member.roles = [_role(GUILD, default=True), *(_role(r) for r in role_ids)]
    return member


@asynccontextmanager
async def _log_context(*_a: Any, **_kw: Any) -> AsyncIterator[MagicMock]:
    yield MagicMock()


class PickerTests(IsolatedAsyncioTestCase):
    async def test_button_sends_an_ephemeral_member_picker(self) -> None:
        interaction = MagicMock()
        interaction.response.send_message = AsyncMock()
        with patch.object(base, "discord_log_context", _log_context):
            await OnBehalfButton(5).callback(interaction)
        args, kwargs = interaction.response.send_message.call_args
        self.assertTrue(kwargs["ephemeral"])
        view = kwargs["view"]
        self.assertIsInstance(view, OnBehalfPickerView)
        [select] = view.children
        self.assertIsInstance(select, discord.ui.UserSelect)
        self.assertEqual(select.max_values, 1)

    async def test_selection_sends_both_members_and_shows_the_outcome(self) -> None:
        select = OnBehalfMemberSelect(5)
        target = _member(22, 111)
        interaction = MagicMock()
        interaction.user = _member(11, 333)
        interaction.guild_id = GUILD
        interaction.response.defer = AsyncMock()
        interaction.edit_original_response = AsyncMock()
        result = {
            "action": "signed_up",
            "status": "approved",
            "event_id": 5,
            "event": EVENT,
            "target_name": "Tom",
        }
        with (
            patch.object(base, "discord_log_context", _log_context),
            patch.object(type(select), "values", property(lambda self: [target])),
            patch.object(base, "on_behalf_signup", return_value=result) as call,
        ):
            await select.callback(interaction)
        call.assert_called_once_with(
            event_id=5,
            actor_discord_id="11",
            target_discord_id="22",
            target_role_ids=["111"],
            member_role_ids=["333"],
            guild_id=str(GUILD),
        )
        interaction.response.defer.assert_awaited_once_with()
        kwargs = interaction.edit_original_response.call_args.kwargs
        self.assertIn("Signed up **Tom**", kwargs["content"])
        self.assertIsNone(kwargs["view"])


@override_settings(SITE_URL="https://site.example")
class ReplyTests(SimpleTestCase):
    def test_refusal_is_an_embed_titled_with_the_member(self) -> None:
        reply = on_behalf_reply(
            {
                "action": "refused",
                "event_id": 5,
                "event": EVENT,
                "target_name": "Tom",
                "reasons": [
                    {
                        "code": "profile_incomplete",
                        "severity": "block",
                        "rule": "on-behalf",
                        "message": "Tom needs to finish their game profile.",
                        "fix": None,
                        "fixes": [],
                        "params": {},
                    }
                ],
            },
            event_id=5,
        )
        assert reply.embed is not None
        self.assertEqual(reply.embed.title, "We couldn't sign up Tom")
        self.assertIn("finish their game profile", reply.embed.fields[0].value)
        self.assertIsNone(reply.content)

    def test_pending_and_error_text(self) -> None:
        pending = on_behalf_reply(
            {
                "action": "signed_up",
                "status": "pending_approval",
                "event": EVENT,
                "target_name": "Tom",
            },
            event_id=5,
        )
        self.assertIn("pending staff approval", pending.content or "")
        error = on_behalf_reply({"action": "error", "message": "Nope."}, event_id=5)
        self.assertEqual(error.content, "❌ Nope.")


class ClientTests(TestCase):
    def test_posts_the_request_and_validates_the_reply(self) -> None:
        resp = MagicMock(ok=True)
        resp.json.return_value = {"action": "signed_up", "target_name": "Tom"}
        with patch.object(signup_actions.transport, "post", return_value=resp) as post:
            result = signup_actions.on_behalf_signup(
                event_id=5,
                actor_discord_id="11",
                target_discord_id="22",
                target_role_ids=["111"],
                member_role_ids=["333"],
                guild_id="9",
            )
        path, body = post.call_args.args
        self.assertEqual(path, "/discord/on-behalf-signup/")
        self.assertEqual(
            OnBehalfSignupRequest.model_validate(body).target_role_ids, ["111"]
        )
        self.assertEqual(body["member_role_ids"], ["333"])
        self.assertEqual(result["target_name"], "Tom")

    def test_unavailable_backend_is_an_error(self) -> None:
        with patch.object(signup_actions.transport, "post", return_value=None):
            result = signup_actions.on_behalf_signup(
                event_id=5, actor_discord_id="11", target_discord_id="22"
            )
        self.assertEqual(result["action"], "error")
