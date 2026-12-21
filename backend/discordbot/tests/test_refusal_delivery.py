from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock
from unittest.mock import patch as mock_patch

import discord
from django.test import override_settings

from discordbot.components.base import (
    ScreenshotUploadModal,
    SignupButton,
    TentativeButton,
)
from discordbot.components.deadlock import DeadlockSignupModal
from discordbot.components.default import DefaultSignupModal
from discordbot.components.dota import (
    BattleCupTierSelect,
    DotaSignupModal,
    RankDetailsView,
    StarSelect,
)
from discordbot.refusals import PENDING_TITLE, REFUSAL_TITLE
from notifications.interaction import reply_refused
from notifications.signup_replies import refusal_reply, signed_up_reply

SITE = "https://site.example"
EVENT_URL = f"{SITE}/events/42"
SEAM = "notifications.interaction.reply_to_member"


def _reason(code: str = "steam_id_missing") -> dict[str, Any]:
    return {
        "code": code,
        "severity": "block",
        "rule": "require-steam",
        "message": "Add your Steam ID.",
        "fixes": [{"kind": "link_steam", "url": f"{SITE}/edit-profile"}],
    }


def _event() -> dict[str, Any]:
    return {"event_id": 42, "title": "Friday Inhouse", "url": EVENT_URL}


def refused(**extra: Any) -> dict[str, Any]:
    return {
        "action": "refused",
        "message": "We couldn't sign you up.",
        "event_id": 42,
        "event": _event(),
        "reasons": [_reason()],
        **extra,
    }


def pending() -> dict[str, Any]:
    return {
        "action": "signed_up",
        "status": "pending_approval",
        "unmet_labels": ["Rank not declared"],
        "event_id": 42,
        "event": _event(),
        "reasons": [_reason("mmr_unverified") | {"severity": "needs_approval"}],
    }


def _urls(view: discord.ui.View | None) -> list[str]:
    assert view is not None
    return [c.url for c in view.children if isinstance(c, discord.ui.Button)]


@asynccontextmanager
async def _fake_log_context(*_a: object, **_k: object) -> AsyncIterator[MagicMock]:
    yield MagicMock()


def _interaction() -> MagicMock:
    interaction = MagicMock()
    interaction.user.id = 7
    interaction.user.name = "alice"
    interaction.data = {}
    interaction.response.is_done = MagicMock(return_value=False)
    interaction.response.edit_message = AsyncMock()
    interaction.response.send_message = AsyncMock()

    async def _defer(*_args: object, **_kwargs: object) -> None:
        interaction.response.is_done.return_value = True

    interaction.response.defer = AsyncMock(side_effect=_defer)
    interaction.followup.send = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    return interaction


class _Site(IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.enterContext(override_settings(SITE_URL=SITE))


class ReplyBuilderTests(_Site):
    async def test_refusal_renders_embed_and_fix_buttons(self) -> None:
        reply = refusal_reply(refused(), event_id=42)
        self.assertIsNone(reply.content)
        assert reply.embed is not None
        self.assertEqual(reply.embed.title, REFUSAL_TITLE)
        self.assertEqual(_urls(reply.view), [f"{SITE}/edit-profile", EVENT_URL])

    def test_refusal_without_reasons_falls_back_to_message(self) -> None:
        reply = refusal_reply(refused(reasons=[]), event_id=42)
        self.assertEqual(reply.content, "❌ We couldn't sign you up.")
        self.assertIsNone(reply.embed)

    async def test_pending_lists_reasons_with_fixes(self) -> None:
        reply = signed_up_reply(pending(), event_id=42)
        self.assertEqual(reply.content, "✅ Your RSVP is pending staff approval")
        assert reply.embed is not None
        self.assertEqual(reply.embed.title, PENDING_TITLE)
        self.assertIn(EVENT_URL, _urls(reply.view))

    def test_approved_signup_is_plain_text(self) -> None:
        reply = signed_up_reply(
            {"action": "signed_up", "status": "accepted"}, event_id=42
        )
        self.assertIsNone(reply.embed)
        self.assertIsNone(reply.view)
        self.assertIn("accepted", reply.content or "")

    def test_signup_reply_carries_the_ready_check_note(self) -> None:
        event = {"event_id": 42, "title": "t", "url": EVENT_URL}
        note = "Watch for the ready-check DM."
        reply = signed_up_reply(
            {
                "action": "signed_up",
                "status": "accepted",
                "event": {**event, "confirmation_note": note},
            },
            event_id=42,
        )
        self.assertTrue((reply.content or "").endswith(f"\n{note}"))

    async def test_missing_presentation_links_the_event_page(self) -> None:
        reply = refusal_reply(refused(event=None), event_id=42)
        self.assertEqual(_urls(reply.view)[-1], EVENT_URL)

    async def test_reply_refused_records_refused_result(self) -> None:
        interaction = _interaction()
        with mock_patch(SEAM, new_callable=AsyncMock) as respond:
            await reply_refused(interaction, refused(), event_id=42)
        kwargs = respond.await_args.kwargs
        self.assertEqual(kwargs["result"], "refused")
        self.assertEqual(kwargs["event"].event_id, 42)
        self.assertEqual(respond.await_args.args[1], "rsvp.signup_receipt")
        self.assertEqual(kwargs["embed"].title, REFUSAL_TITLE)


class ComponentRefusalDispatchTests(_Site):
    async def _run_modal(self, modal: discord.ui.Modal, target: str) -> AsyncMock:
        with (
            mock_patch(target, return_value=refused()),
            mock_patch(SEAM, new_callable=AsyncMock) as respond,
            mock_patch(
                f"{type(modal).__module__}.discord_log_context", _fake_log_context
            ),
        ):
            await modal.on_submit(_interaction())
        return respond

    def _assert_refusal(self, respond: AsyncMock) -> None:
        respond.assert_awaited_once()
        kwargs = respond.await_args.kwargs
        self.assertEqual(kwargs["result"], "refused")
        self.assertEqual(kwargs["embed"].title, REFUSAL_TITLE)

    async def test_signup_button(self) -> None:
        with (
            mock_patch(
                "discordbot.components.base.signup_button", return_value=refused()
            ),
            mock_patch(SEAM, new_callable=AsyncMock) as respond,
            mock_patch(
                "discordbot.components.base.discord_log_context", _fake_log_context
            ),
        ):
            await SignupButton(42).callback(_interaction())
        self._assert_refusal(respond)

    async def test_tentative_refusal_and_duplicate(self) -> None:
        for action in ("refused", "already_tentative"):
            with self.subTest(action=action):
                with (
                    mock_patch(
                        "discordbot.components.base.tentative_button",
                        return_value=refused(action=action),
                    ),
                    mock_patch(SEAM, new_callable=AsyncMock) as respond,
                    mock_patch(
                        "discordbot.components.base.discord_log_context",
                        _fake_log_context,
                    ),
                ):
                    await TentativeButton(42).callback(_interaction())
                self._assert_refusal(respond)

    async def test_pending_signup_button_shows_reasons(self) -> None:
        with (
            mock_patch(
                "discordbot.components.base.signup_button", return_value=pending()
            ),
            mock_patch(SEAM, new_callable=AsyncMock) as respond,
            mock_patch(
                "discordbot.components.base.discord_log_context", _fake_log_context
            ),
        ):
            await SignupButton(42).callback(_interaction())
        kwargs = respond.await_args.kwargs
        self.assertEqual(kwargs["result"], "signed_up")
        self.assertEqual(kwargs["embed"].title, PENDING_TITLE)

    async def test_modal_families(self) -> None:
        cases = [
            (
                DefaultSignupModal(42),
                "discordbot.components.default.signup_modal_submit",
            ),
            (
                DeadlockSignupModal(42),
                "discordbot.components.deadlock.signup_modal_submit",
            ),
            (
                DotaSignupModal(42, prefill={}, config={}),
                "discordbot.components.dota.signup_modal_submit",
            ),
        ]
        for modal, target in cases:
            with self.subTest(modal=type(modal).__name__):
                self._assert_refusal(await self._run_modal(modal, target))

    async def test_screenshot_modal(self) -> None:
        modal = ScreenshotUploadModal(42, "rank")
        if modal.url_input is not None:
            modal.url_input._value = "https://files.catbox.moe/x.png"
        result = refused(success=False, signed_up=False)
        with (
            mock_patch(
                "discordbot.components.base.screenshot_upload", return_value=result
            ),
            mock_patch(SEAM, new_callable=AsyncMock) as respond,
            mock_patch(
                "discordbot.components.base.discord_log_context", _fake_log_context
            ),
        ):
            interaction = _interaction()
            await modal.on_submit(interaction)
        self._assert_refusal(respond)
        interaction.response.send_message.assert_not_called()


class DotaFinalStepTests(_Site):
    async def _final(self, component: Any, target: str, result: dict[str, Any]):
        interaction = _interaction()
        with (
            mock_patch(target, return_value=result),
            mock_patch(
                "discordbot.components.dota.discord_log_context", _fake_log_context
            ),
        ):
            await component.callback(interaction)
        interaction.edit_original_response.assert_awaited_once()
        return interaction.edit_original_response.await_args.kwargs

    def _components(self) -> list[tuple[Any, str]]:
        cup_view = RankDetailsView(event_id=42, rank_status="never")
        cup = next(c for c in cup_view.children if isinstance(c, BattleCupTierSelect))
        cup._values = ["3"]
        star_view = RankDetailsView(
            event_id=42, rank_status="active", selected_medal="Archon"
        )
        star = next(c for c in star_view.children if isinstance(c, StarSelect))
        star._values = ["2"]
        return [
            (cup, "discordbot.components.dota.battle_cup_submit"),
            (star, "discordbot.components.dota.rank_medal_select"),
        ]

    async def test_refusal_replaces_the_step_privately(self) -> None:
        for component, target in self._components():
            with self.subTest(target=target):
                kwargs = await self._final(component, target, refused())
                self.assertEqual(kwargs["embed"].title, REFUSAL_TITLE)
                self.assertIn(EVENT_URL, _urls(kwargs["view"]))

    async def test_pending_shows_reasons(self) -> None:
        for component, target in self._components():
            with self.subTest(target=target):
                kwargs = await self._final(component, target, pending())
                self.assertIn("pending staff approval", kwargs["content"])
                self.assertEqual(kwargs["embed"].title, PENDING_TITLE)

    async def test_approved_keeps_plain_text(self) -> None:
        for component, target in self._components():
            with self.subTest(target=target):
                kwargs = await self._final(
                    component, target, {"action": "signed_up", "status": "accepted"}
                )
                self.assertIn("accepted", kwargs["content"])
                self.assertIsNone(kwargs["embed"])
                self.assertIsNone(kwargs["view"])
