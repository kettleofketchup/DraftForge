import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock
from unittest.mock import patch as mock_patch

import discord
from django.test import TestCase

from app.models import GameType
from discordbot.components import (
    BattleCupTierSelect,
    DeadlockComponents,
    DeadlockSignupModal,
    DeclineButton,
    DefaultComponents,
    DefaultSignupModal,
    DotaComponents,
    DotaSignupModal,
    EventSignupView,
    FriendIdReentryButton,
    FriendIdReentryView,
    MedalSelect,
    PositionConfirmButton,
    PositionSelectView,
    RankDetailsView,
    StarSelect,
    TentativeButton,
)
from discordbot.components.base import STALE_SIGNUP_MESSAGE, ScreenshotUploadModal
from discordbot.custom_ids import SignupFriendId
from events.discord.handlers import handle_save_positions
from events.schemas import DeadlockModalConfig, DotaModalConfig, SignupInputPatch


def run_async(coro):
    """Run an async function in a new event loop.

    discord.py 2.x Views/Modals require a running event loop at construction time
    (asyncio.get_running_loop() in View.__init__), so all construction must happen
    inside an async context.
    """
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


class EventSignupViewTest(TestCase):
    def test_view_has_signup_button(self):
        async def _test():
            view = EventSignupView(event_id=42, has_repeater=False)
            custom_ids = [c.custom_id for c in view.children if hasattr(c, "custom_id")]
            self.assertIn("event_signup:42", custom_ids)

        run_async(_test())

    def test_view_has_notify_button_when_repeater(self):
        async def _test():
            view = EventSignupView(event_id=42, has_repeater=True)
            custom_ids = [c.custom_id for c in view.children if hasattr(c, "custom_id")]
            self.assertIn("event_notify:42", custom_ids)

        run_async(_test())

    def test_view_no_notify_button_without_repeater(self):
        async def _test():
            view = EventSignupView(event_id=42, has_repeater=False)
            custom_ids = [
                c.custom_id
                for c in view.children
                if hasattr(c, "custom_id") and c.custom_id
            ]
            self.assertNotIn("event_notify:42", custom_ids)

        run_async(_test())

    def test_view_has_link_button(self):
        async def _test():
            view = EventSignupView(
                event_id=42, has_repeater=False, site_url="https://example.com"
            )
            link_buttons = [
                c for c in view.children if isinstance(c, discord.ui.Button) and c.url
            ]
            self.assertEqual(len(link_buttons), 1)
            self.assertIn("/events/42", link_buttons[0].url)

        run_async(_test())

    def test_view_is_persistent(self):
        async def _test():
            view = EventSignupView(event_id=42, has_repeater=False)
            self.assertIsNone(view.timeout)

        run_async(_test())


def _dota_modal(event_id, prefill=None, config=None):
    """Build a Dota signup modal via the provider (replaces EventSignupModal)."""
    cfg = config if config is not None else DotaModalConfig().model_dump()
    return DotaComponents().build_signup_modal(event_id, prefill or {}, cfg)


def _friend_id_inputs(modal):
    """The Steam Friend ID fields on a modal, matched by custom_id prefix.

    The prefix is `signup_friend_id`, not "steam" — filtering on the label word
    matches nothing and makes the assertion vacuous.
    """
    return [
        i
        for i in modal.children
        if getattr(i, "custom_id", "").startswith(SignupFriendId.PREFIX)
    ]


def _deadlock_modal(event_id, prefill=None, config=None):
    cfg = config if config is not None else DeadlockModalConfig().model_dump()
    return DeadlockComponents().build_signup_modal(event_id, prefill or {}, cfg)


class EventSignupModalTest(TestCase):
    def test_dota_modal_components_are_textinput_or_label(self):
        """Modal items must be TextInput or Label (Label wraps Select for components-v2)."""

        async def _test():
            modal = _dota_modal(event_id=42, prefill={})
            allowed = (discord.ui.TextInput, discord.ui.Label)
            for item in modal.children:
                self.assertIsInstance(
                    item,
                    allowed,
                    f"Modal contains unsupported item: {type(item)}",
                )

        run_async(_test())

    def test_dota_modal_has_friend_id_and_rank_status(self):
        """Dota modal collects friend_id (when missing) and rank_status; positions
        are gathered in a follow-up ephemeral, not in the modal."""

        async def _test():
            modal = _dota_modal(event_id=42, prefill={})
            custom_ids = []
            for item in modal.children:
                if hasattr(item, "custom_id") and item.custom_id:
                    custom_ids.append(item.custom_id)
                # Label wraps a component (e.g. Select) where the custom_id lives
                wrapped = getattr(item, "component", None)
                if wrapped is not None and getattr(wrapped, "custom_id", None):
                    custom_ids.append(wrapped.custom_id)
            self.assertTrue(
                any("friend_id" in cid for cid in custom_ids),
                f"missing friend_id in {custom_ids}",
            )
            self.assertTrue(
                any("rank_status" in cid for cid in custom_ids),
                f"missing rank_status in {custom_ids}",
            )

        run_async(_test())

    def test_deadlock_modal_has_rank_and_date(self):
        async def _test():
            modal = _deadlock_modal(event_id=42, prefill={})
            custom_ids = [item.custom_id for item in modal.children]
            self.assertTrue(any("deadlock_rank" in cid for cid in custom_ids))
            self.assertTrue(any("deadlock_date" in cid for cid in custom_ids))

        run_async(_test())

    def test_steam_input_shown_when_friend_id_unknown(self):
        async def _test():
            modal = _dota_modal(event_id=42, prefill={})
            self.assertEqual(len(_friend_id_inputs(modal)), 1)

        run_async(_test())

    def test_steam_input_omitted_when_friend_id_prefilled(self):
        async def _test():
            modal = _dota_modal(event_id=42, prefill={"friend_id": "12345"})
            self.assertEqual(_friend_id_inputs(modal), [])

        run_async(_test())

    def test_dota_friend_id_placeholder_mentions_dotabuff(self):
        async def _test():
            (field,) = _friend_id_inputs(_dota_modal(event_id=42))
            self.assertIn("Dotabuff", field.placeholder)

        run_async(_test())

    def test_deadlock_friend_id_placeholder_uses_steam_wording(self):
        async def _test():
            (field,) = _friend_id_inputs(_deadlock_modal(event_id=42))
            self.assertEqual(
                field.placeholder, "Your Steam Friend Code (Friends > Add a Friend)"
            )

        run_async(_test())

    def test_default_friend_id_placeholder_uses_steam_wording(self):
        async def _test():
            modal = DefaultComponents().build_signup_modal(
                42, {}, {"require_steam_id": True}
            )
            (field,) = _friend_id_inputs(modal)
            self.assertNotIn("Dotabuff", field.placeholder)

        run_async(_test())

    def test_max_5_components(self):
        async def _test():
            modal = _dota_modal(event_id=42, prefill={})
            self.assertLessEqual(len(modal.children), 5)

        run_async(_test())


class RankDetailsViewTest(TestCase):
    def test_active_rank_has_medal_select(self):
        async def _test():
            view = RankDetailsView(event_id=42, rank_status="active")
            has_select = any(isinstance(c, discord.ui.Select) for c in view.children)
            self.assertTrue(has_select)

        run_async(_test())

    def test_previous_rank_has_medal_select(self):
        # RankDetailsView is now all-selects (medal+star for active/previous,
        # battle-cup tier for never).
        async def _test():
            view = RankDetailsView(event_id=42, rank_status="previous")
            self.assertTrue(
                any(isinstance(c, discord.ui.Select) for c in view.children)
            )

        run_async(_test())

    def test_never_rank_has_battlecup_select(self):
        async def _test():
            view = RankDetailsView(event_id=42, rank_status="never")
            self.assertTrue(
                any(isinstance(c, discord.ui.Select) for c in view.children)
            )

        run_async(_test())


# ---------------------------------------------------------------------------
# Regression test: MedalSelect → StarSelect medal-encoding race
#
# Verifies that picking "Crusader" in MedalSelect rebuilds the view such that
# StarSelect.custom_id is `rank_star:{event_id}:Crusader` — NOT the initial
# default of `rank_star:{event_id}:Herald`. Without the fix in
# backend/discordbot/components/dota.py:MedalSelect.callback, this test would fail.
# ---------------------------------------------------------------------------


class TestMedalSelectRebuildsView(IsolatedAsyncioTestCase):
    async def test_callback_rebuilds_view_with_medal_in_star_custom_id(self):
        event_id = 42
        medal = next(
            c
            for c in RankDetailsView(event_id, rank_status="active").children
            if isinstance(c, MedalSelect)
        )
        # discord.py populates `values` from the user's selection before callback fires
        medal._values = ["Crusader"]  # private attr used by ui.Select

        # Mock the interaction.response.edit_message
        interaction = MagicMock()
        interaction.response.edit_message = AsyncMock()

        await medal.callback(interaction)

        # edit_message must have been called once
        interaction.response.edit_message.assert_awaited_once()
        kwargs = interaction.response.edit_message.call_args.kwargs

        # The new view must contain a StarSelect with custom_id encoding "Crusader"
        view = kwargs["view"]
        star_selects = [c for c in view.children if isinstance(c, StarSelect)]
        self.assertEqual(len(star_selects), 1)
        self.assertEqual(star_selects[0].custom_id, f"rank_star:{event_id}:Crusader")

        # Content includes the medal name
        self.assertIn("Crusader", kwargs["content"])

    async def test_callback_preserves_previous_rank_status(self):
        event_id = 99
        medal = next(
            c
            for c in RankDetailsView(event_id, rank_status="previous").children
            if isinstance(c, MedalSelect)
        )
        medal._values = ["Divine"]

        interaction = MagicMock()
        interaction.response.edit_message = AsyncMock()

        await medal.callback(interaction)

        kwargs = interaction.response.edit_message.call_args.kwargs
        # Label should say "Previous rank", not "Rank"
        self.assertIn("Previous rank", kwargs["content"])
        # Rebuilt view's StarSelect should still be in active/previous mode
        view = kwargs["view"]
        star = next(c for c in view.children if isinstance(c, StarSelect))
        self.assertEqual(star.rank_status, "previous")


class PositionConfirmButtonCallbackTest(TestCase):
    """PositionConfirmButton.callback routes the positions write through
    apply_signup_input.

    The callback now calls the internal-API wrapper
    ``signup_actions.save_positions`` (HTTP). For this test we short-circuit
    the wrapper to call ``handle_save_positions`` in-process (mirrors the
    ``_patch_signup_button_inproc`` shim in test_signup_logging.py) so we
    can still pin the contract: "callback collects Select values and
    forwards them to apply_signup_input as a SignupInputPatch".
    """

    def test_callback_calls_apply_signup_input_with_positions(self):
        async def _test():
            view = PositionSelectView(event_id=42, rank_status="active")
            # discord.py 2.x Select.values is a property backed by _values
            # (with an interaction-context override that doesn't apply here).
            # Setting _values directly drives the property the callback reads.
            view.pos_1._values = ["1"]
            view.pos_2._values = ["2"]
            view.pos_3._values = ["3"]

            button = next(
                c for c in view.children if isinstance(c, PositionConfirmButton)
            )

            interaction = MagicMock(spec=discord.Interaction)
            interaction.user = MagicMock()
            interaction.user.id = "100000000000000001"
            interaction.response = MagicMock()
            interaction.response.edit_message = AsyncMock()
            interaction.edit_original_response = AsyncMock()

            fake_event = MagicMock()
            fake_event.pk = 42
            fake_event.game_type = GameType.DOTA2
            fake_org_user = MagicMock()

            with (
                mock_patch(
                    "discordbot.components.dota.save_positions",
                    side_effect=handle_save_positions,
                ),
                mock_patch(
                    "events.discord._shared.Event.objects.select_related"
                ) as mock_sr,
                mock_patch(
                    # DotaHandler.save_positions imports _get_org_user into the
                    # provider namespace, so patch it there (not _shared).
                    "events.discord.providers.dota._get_org_user",
                    return_value=(fake_org_user, MagicMock()),
                ),
                mock_patch("events.signups.input.apply_signup_input") as spy,
            ):
                mock_sr.return_value.get.return_value = fake_event

                await button.callback(interaction)

            spy.assert_called_once()
            patch_arg = spy.call_args.kwargs["patch"]
            self.assertIsInstance(patch_arg, SignupInputPatch)
            self.assertEqual(set(patch_arg.positions), {1, 2, 3})
            self.assertEqual(spy.call_args.kwargs["org_user"], fake_org_user)
            self.assertEqual(spy.call_args.kwargs["event"], fake_event)

        run_async(_test())


@asynccontextmanager
async def _fake_log_context(
    *_args: object, **_kwargs: object
) -> AsyncIterator[MagicMock]:
    yield MagicMock()


class DeclineButtonCallbackTest(IsolatedAsyncioTestCase):
    async def test_callback_passes_discord_username(self) -> None:
        interaction = MagicMock()
        interaction.user.id = 5
        interaction.user.name = "alice"
        with (
            mock_patch(
                "discordbot.components.base.decline_button",
                return_value={"action": "declined"},
            ) as mock_decline,
            mock_patch(
                "discordbot.components.base.respond_to_signup_user",
                new_callable=AsyncMock,
            ),
            mock_patch(
                "discordbot.components.base.discord_log_context", _fake_log_context
            ),
        ):
            await DeclineButton(1).callback(interaction)
        mock_decline.assert_called_once_with(
            event_id=1, discord_user_id="5", discord_username="alice"
        )


def _component_interaction() -> MagicMock:
    interaction = MagicMock()
    interaction.user.id = 7
    interaction.response.is_done = MagicMock(return_value=False)
    interaction.response.edit_message = AsyncMock()

    async def _defer(*_args: object, **_kwargs: object) -> None:
        interaction.response.is_done.return_value = True

    interaction.response.defer = AsyncMock(side_effect=_defer)
    interaction.response.send_message = AsyncMock()
    interaction.followup.send = AsyncMock()
    interaction.edit_original_response = AsyncMock()
    return interaction


class SubmitOnceGuardTest(IsolatedAsyncioTestCase):
    """Submitting components ACK with the disabled view and run the backend
    call at most once per view, even when discord.py dispatches a second click
    (View._scheduled_task never checks ``item.disabled``)."""

    async def test_position_confirm_double_click_saves_once(self) -> None:
        view = PositionSelectView(event_id=42, rank_status="active")
        view.pos_1._values = ["1"]
        view.pos_2._values = ["2"]
        button = next(c for c in view.children if isinstance(c, PositionConfirmButton))
        first, second = _component_interaction(), _component_interaction()

        with (
            mock_patch(
                "discordbot.components.dota.save_positions",
                return_value={"action": "positions_saved"},
            ) as save,
            mock_patch(
                "discordbot.components.dota.discord_log_context", _fake_log_context
            ),
        ):
            await asyncio.gather(button.callback(first), button.callback(second))

        save.assert_called_once()
        first.response.edit_message.assert_awaited_once_with(view=view)
        self.assertTrue(all(item.disabled for item in view.children))
        second.response.edit_message.assert_not_called()
        second.response.defer.assert_awaited_once()

    async def test_battle_cup_double_click_submits_once(self) -> None:
        view = RankDetailsView(event_id=42, rank_status="never")
        select = next(c for c in view.children if isinstance(c, BattleCupTierSelect))
        select._values = ["3"]
        first, second = _component_interaction(), _component_interaction()

        with (
            mock_patch(
                "discordbot.components.dota.battle_cup_submit",
                return_value={"action": "signed_up", "status": "accepted"},
            ) as submit,
            mock_patch(
                "discordbot.components.dota.discord_log_context", _fake_log_context
            ),
        ):
            await select.callback(first)
            await select.callback(second)

        submit.assert_called_once()
        first.response.edit_message.assert_awaited_once_with(view=view)
        second.response.defer.assert_awaited_once()

    async def test_star_select_double_click_submits_once(self) -> None:
        view = RankDetailsView(
            event_id=42, rank_status="active", selected_medal="Archon"
        )
        star = next(c for c in view.children if isinstance(c, StarSelect))
        star._values = ["2"]
        first, second = _component_interaction(), _component_interaction()

        with (
            mock_patch(
                "discordbot.components.dota.rank_medal_select",
                return_value={"action": "signed_up", "status": "accepted"},
            ) as submit,
            mock_patch(
                "discordbot.components.dota.discord_log_context", _fake_log_context
            ),
        ):
            await star.callback(first)
            await star.callback(second)

        submit.assert_called_once_with(
            event_id=42, discord_user_id="7", medal="Archon 2"
        )
        second.response.defer.assert_awaited_once()

    async def test_backend_failure_after_ack_reports_error(self) -> None:
        view = RankDetailsView(event_id=42, rank_status="never")
        select = next(c for c in view.children if isinstance(c, BattleCupTierSelect))
        select._values = ["3"]
        interaction = _component_interaction()

        with (
            mock_patch(
                "discordbot.components.dota.battle_cup_submit",
                side_effect=RuntimeError("backend down"),
            ),
            mock_patch(
                "discordbot.components.dota.discord_log_context", _fake_log_context
            ),
        ):
            with self.assertRaises(RuntimeError):
                await select.callback(interaction)

        interaction.edit_original_response.assert_awaited_once_with(
            content="❌ Something went wrong. Please try again.", view=None
        )

    async def test_failed_ack_unlocks_view_so_retry_submits(self) -> None:
        """If the type-7 ACK raises (10062 after the 3s window), nothing
        reached the client, so the retry must run the backend call rather
        than hit the duplicate-submit branch."""
        view = RankDetailsView(event_id=42, rank_status="never")
        select = next(c for c in view.children if isinstance(c, BattleCupTierSelect))
        select._values = ["3"]
        first, second = _component_interaction(), _component_interaction()
        first.response.edit_message.side_effect = discord.NotFound(
            MagicMock(status=404, reason="Not Found"), "Unknown interaction"
        )

        with (
            mock_patch(
                "discordbot.components.dota.battle_cup_submit",
                return_value={"action": "signed_up", "status": "accepted"},
            ) as submit,
            mock_patch(
                "discordbot.components.dota.discord_log_context", _fake_log_context
            ),
        ):
            with self.assertRaises(discord.NotFound):
                await select.callback(first)
            self.assertFalse(view._submitted)
            self.assertFalse(any(item.disabled for item in view.children))
            await select.callback(second)

        submit.assert_called_once()
        second.response.edit_message.assert_awaited_once_with(view=view)
        second.response.defer.assert_not_called()

    async def test_medal_pick_after_star_submit_does_not_rearm_view(self) -> None:
        view = RankDetailsView(
            event_id=42, rank_status="active", selected_medal="Archon"
        )
        star = next(c for c in view.children if isinstance(c, StarSelect))
        medal = next(c for c in view.children if isinstance(c, MedalSelect))
        star._values = ["2"]
        medal._values = ["Legend"]
        first, second = _component_interaction(), _component_interaction()

        with (
            mock_patch(
                "discordbot.components.dota.rank_medal_select",
                return_value={"action": "signed_up", "status": "accepted"},
            ),
            mock_patch(
                "discordbot.components.dota.discord_log_context", _fake_log_context
            ),
        ):
            await star.callback(first)
            await medal.callback(second)

        second.response.edit_message.assert_not_called()
        second.response.defer.assert_awaited_once()


class UnexpectedModalResultTest(IsolatedAsyncioTestCase):
    """Defensive catch-all: a modal that gets an action it has no branch for
    (bot/backend protocol drift) still ACKs with a "press Sign Up again"
    reply. A game change between open and submit is rejected by the backend
    before dispatch, so these mock an action the real backend would not send
    to that modal."""

    async def test_deadlock_modal_replies_on_unknown_action(self) -> None:
        from discordbot.components.base import STALE_SIGNUP_MESSAGE
        from discordbot.components.deadlock import DeadlockSignupModal

        modal = DeadlockSignupModal(event_id=9, prefill={}, config={})
        interaction = _component_interaction()

        with (
            mock_patch(
                "discordbot.components.deadlock.signup_modal_submit",
                return_value={"action": "needs_rank_status"},
            ) as submit,
            mock_patch(
                "discordbot.components.deadlock.discord_log_context",
                _fake_log_context,
            ),
        ):
            await modal.on_submit(interaction)

        self.assertEqual(submit.call_args.kwargs["game_type"], GameType.DEADLOCK)
        interaction.followup.send.assert_awaited_once_with(
            STALE_SIGNUP_MESSAGE, ephemeral=True
        )
        interaction.response.send_message.assert_not_awaited()

    async def test_dota_modal_replies_on_unknown_action(self) -> None:
        from discordbot.components.base import STALE_SIGNUP_MESSAGE
        from discordbot.components.dota import DotaSignupModal

        modal = DotaSignupModal(event_id=9, prefill={}, config={})
        interaction = _component_interaction()

        with (
            mock_patch(
                "discordbot.components.dota.signup_modal_submit",
                return_value={"action": "needs_modal"},
            ) as submit,
            mock_patch(
                "discordbot.components.dota.discord_log_context",
                _fake_log_context,
            ),
        ):
            await modal.on_submit(interaction)

        self.assertEqual(submit.call_args.kwargs["game_type"], GameType.DOTA2)
        interaction.followup.send.assert_awaited_once_with(
            STALE_SIGNUP_MESSAGE, ephemeral=True
        )
        interaction.response.send_message.assert_not_awaited()

    def test_stale_messages_share_one_text(self) -> None:
        from discordbot.components.base import STALE_SIGNUP_MESSAGE
        from events.schemas import STALE_MODAL_MESSAGE

        self.assertEqual(STALE_SIGNUP_MESSAGE, f"❌ {STALE_MODAL_MESSAGE}")

    async def test_default_modal_replies_on_unknown_action(self) -> None:
        from discordbot.components.base import STALE_SIGNUP_MESSAGE
        from discordbot.components.default import DefaultSignupModal

        modal = DefaultSignupModal(event_id=9, prefill={}, config={})
        interaction = _component_interaction()

        with (
            mock_patch(
                "discordbot.components.default.signup_modal_submit",
                return_value={"action": "needs_rank_details"},
            ) as submit,
            mock_patch(
                "discordbot.components.default.discord_log_context",
                _fake_log_context,
            ),
        ):
            await modal.on_submit(interaction)

        self.assertIsNone(submit.call_args.kwargs["game_type"])
        interaction.followup.send.assert_awaited_once_with(
            STALE_SIGNUP_MESSAGE, ephemeral=True
        )
        interaction.response.send_message.assert_not_awaited()


class SignupModalDeferTest(IsolatedAsyncioTestCase):
    """Signup modals ACK with a thinking defer before the backend call, which
    may run a Steam lookup, so every later reply goes through followup."""

    MODALS = (
        ("deadlock", DeadlockSignupModal),
        ("dota", DotaSignupModal),
        ("default", DefaultSignupModal),
    )

    async def _submit(
        self, module: str, modal_cls: type, result: dict[str, object]
    ) -> tuple[MagicMock, list[bool]]:
        modal = modal_cls(event_id=9, prefill={}, config={})
        interaction = _component_interaction()
        deferred_at_call: list[bool] = []

        def backend(**_kwargs: object) -> dict[str, object]:
            deferred_at_call.append(interaction.response.defer.await_count == 1)
            return result

        with (
            mock_patch(
                f"discordbot.components.{module}.signup_modal_submit",
                side_effect=backend,
            ),
            mock_patch(
                f"discordbot.components.{module}.discord_log_context",
                _fake_log_context,
            ),
        ):
            await modal.on_submit(interaction)
        return interaction, deferred_at_call

    async def test_on_submit_defers_before_backend(self) -> None:
        for module, modal_cls in self.MODALS:
            with self.subTest(module=module):
                interaction, deferred_at_call = await self._submit(
                    module, modal_cls, {"action": "error", "message": "nope"}
                )
                interaction.response.defer.assert_awaited_once_with(
                    ephemeral=True, thinking=True
                )
                self.assertEqual(deferred_at_call, [True])

    async def test_on_submit_error_uses_followup(self) -> None:
        for module, modal_cls in self.MODALS:
            with self.subTest(module=module):
                interaction, _ = await self._submit(
                    module, modal_cls, {"action": "error", "message": "nope"}
                )
                interaction.followup.send.assert_awaited_once_with(
                    "❌ nope", ephemeral=True
                )
                interaction.response.send_message.assert_not_awaited()

    async def test_dota_rank_views_use_followup(self) -> None:
        for action in ("needs_rank_details", "needs_rank_status"):
            with self.subTest(action=action):
                interaction, _ = await self._submit(
                    "dota", DotaSignupModal, {"action": action}
                )
                interaction.followup.send.assert_awaited_once()
                kwargs = interaction.followup.send.await_args.kwargs
                self.assertTrue(kwargs["ephemeral"])
                self.assertIsNotNone(kwargs["view"])
                interaction.response.send_message.assert_not_awaited()


NOTICE = "Steam couldn't be reached to confirm your Friend ID 880001."
NOT_FOUND_MESSAGE = "Steam has no account with Friend ID 880001."
NOT_FOUND_REASON = {
    "code": "steam_account_not_found",
    "severity": "block",
    "rule": "steam-account-exists",
    "message": NOT_FOUND_MESSAGE,
    "fix": None,
    "fixes": [],
    "params": {"account_id": 880001},
}
NOT_FOUND = {
    "action": "refused",
    "message": NOT_FOUND_MESSAGE,
    "reasons": [NOT_FOUND_REASON],
    "game_type": GameType.DOTA2,
    "prefill": {"friend_id": ""},
    "modal_config": DotaModalConfig(require_steam_id=True).model_dump(),
}
TENTATIVE_NOT_FOUND = {
    "action": "refused",
    "message": NOT_FOUND_MESSAGE,
    "reasons": [NOT_FOUND_REASON],
}


def _patch_respond() -> tuple[AsyncMock, object, object]:
    respond = AsyncMock()
    return (
        respond,
        mock_patch("discordbot.components.base.respond_to_signup_user", respond),
        mock_patch("discordbot.signup_responses.respond_to_signup_user", respond),
    )


def _assert_private(test: IsolatedAsyncioTestCase, interaction: MagicMock) -> None:
    for sender in (interaction.response.send_message, interaction.followup.send):
        for call in sender.await_args_list:
            test.assertTrue(call.kwargs.get("ephemeral"), call)


class FriendIdReentryButtonTest(IsolatedAsyncioTestCase):
    async def _press(
        self,
        results: list[dict[str, object]],
        interaction: MagicMock | None = None,
        **button_kwargs: object,
    ) -> tuple[MagicMock, MagicMock, AsyncMock]:
        interaction = interaction or _component_interaction()
        interaction.user.name = "alice"
        button = FriendIdReentryButton(5, **button_kwargs)
        self.respond, base_respond, shared_respond = _patch_respond()
        with (
            mock_patch(
                "discordbot.components.base.signup_button", side_effect=results
            ) as client,
            mock_patch(
                "discordbot.components.base.send_modal_v2", new_callable=AsyncMock
            ) as send_modal,
            base_respond,
            shared_respond,
            mock_patch(
                "discordbot.components.base.discord_log_context", _fake_log_context
            ),
        ):
            await button.callback(interaction)
        return interaction, client, send_modal

    async def test_reopens_provider_modal_with_empty_friend_id(self) -> None:
        interaction, client, send_modal = await self._press([dict(NOT_FOUND)])
        client.assert_called_once_with(
            event_id=5, discord_user_id="7", discord_username="alice"
        )
        send_modal.assert_awaited_once()
        modal = send_modal.await_args.args[1]
        self.assertIsInstance(modal, DotaSignupModal)
        fields = _friend_id_inputs(modal)
        self.assertEqual(len(fields), 1)
        self.assertEqual(fields[0].default, "")
        interaction.response.send_message.assert_not_awaited()

    async def test_uses_stored_config_when_result_lacks_it(self) -> None:
        _, _, send_modal = await self._press(
            [{**TENTATIVE_NOT_FOUND, "game_type": None}],
            game_type=GameType.DEADLOCK,
            prefill={"friend_id": ""},
            modal_config=DeadlockModalConfig(require_steam_id=True).model_dump(),
        )
        modal = send_modal.await_args.args[1]
        self.assertIsInstance(modal, DeadlockSignupModal)
        self.assertEqual(len(_friend_id_inputs(modal)), 1)

    async def test_already_acknowledged_does_not_send_modal(self) -> None:
        interaction = _component_interaction()
        interaction.response.is_done.return_value = True
        _, client, send_modal = await self._press([], interaction=interaction)
        client.assert_not_called()
        send_modal.assert_not_awaited()

    async def test_closed_or_already_signed_up_replies_ephemerally(self) -> None:
        for message in (
            "Signups are closed.",
            "You're already signed up (status: approved).",
        ):
            with self.subTest(message=message):
                interaction, _, send_modal = await self._press(
                    [{"action": "error", "message": message}]
                )
                interaction.response.send_message.assert_awaited_once_with(
                    f"❌ {message}", ephemeral=True
                )
                send_modal.assert_not_awaited()

    async def test_needs_modal_after_fix_opens_returned_modal(self) -> None:
        _, _, send_modal = await self._press(
            [
                {
                    "action": "needs_modal",
                    "game_type": GameType.DOTA2,
                    "prefill": {"friend_id": "880002"},
                    "modal_config": DotaModalConfig().model_dump(),
                }
            ]
        )
        self.assertEqual(_friend_id_inputs(send_modal.await_args.args[1]), [])

    async def test_confirm_signup_defers_and_retries(self) -> None:
        interaction, client, send_modal = await self._press(
            [{"action": "confirm_signup"}, dict(NOT_FOUND)]
        )
        interaction.response.defer.assert_awaited_once_with(
            ephemeral=True, thinking=True
        )
        self.assertTrue(client.call_args_list[1].kwargs["deferred"])
        send_modal.assert_not_awaited()
        self.assertIsInstance(
            self.respond.await_args.kwargs["view"], FriendIdReentryView
        )
        _assert_private(self, interaction)


class FriendIdReentryViewTimeoutTest(IsolatedAsyncioTestCase):
    async def test_timeout_disables_and_edits_followup_message(self) -> None:
        view = FriendIdReentryView(5, GameType.DOTA2, {"friend_id": ""}, {})
        self.assertEqual(view.timeout, 300)
        view.message = MagicMock()
        view.message.edit = AsyncMock()
        await view.on_timeout()
        self.assertTrue(all(item.disabled for item in view.children))
        view.message.edit.assert_awaited_once_with(view=view)

    async def test_timeout_edits_original_response(self) -> None:
        view = FriendIdReentryView(5)
        view.origin = _component_interaction()
        await view.on_timeout()
        view.origin.edit_original_response.assert_awaited_once_with(view=view)

    async def test_timeout_edit_failure_is_swallowed(self) -> None:
        view = FriendIdReentryView(5)
        view.message = MagicMock()
        view.message.edit = AsyncMock(
            side_effect=discord.NotFound(
                MagicMock(status=404, reason="Not Found"), "Unknown Message"
            )
        )
        await view.on_timeout()
        self.assertTrue(view.children[0].disabled)


class TentativeButtonFriendIdTest(IsolatedAsyncioTestCase):
    async def _press(
        self, result: dict[str, object]
    ) -> tuple[MagicMock, AsyncMock, list[bool]]:
        interaction = _component_interaction()
        interaction.user.name = "alice"
        deferred_at_call: list[bool] = []

        def backend(**_kwargs: object) -> dict[str, object]:
            deferred_at_call.append(interaction.response.defer.await_count == 1)
            return result

        respond, base_respond, shared_respond = _patch_respond()
        with (
            mock_patch(
                "discordbot.components.base.tentative_button", side_effect=backend
            ),
            base_respond,
            shared_respond,
            mock_patch(
                "discordbot.components.base.discord_log_context", _fake_log_context
            ),
        ):
            await TentativeButton(3).callback(interaction)
        return interaction, respond, deferred_at_call

    async def test_defers_before_backend(self) -> None:
        interaction, _, deferred_at_call = await self._press({"action": "tentative"})
        interaction.response.defer.assert_awaited_once_with(
            ephemeral=True, thinking=True
        )
        self.assertEqual(deferred_at_call, [True])

    async def test_error_uses_followup(self) -> None:
        interaction, _, _ = await self._press({"action": "error", "message": "closed"})
        interaction.followup.send.assert_awaited_once_with("closed", ephemeral=True)
        interaction.response.send_message.assert_not_awaited()

    async def test_tentative_reply_carries_notice(self) -> None:
        _, respond, _ = await self._press({"action": "tentative", "notice": NOTICE})
        self.assertTrue(respond.await_args.kwargs["content"].endswith(NOTICE))

    async def test_not_found_sends_no_reentry_view(self) -> None:
        interaction, respond, _ = await self._press(dict(TENTATIVE_NOT_FOUND))
        kwargs = respond.await_args.kwargs
        self.assertEqual(kwargs["result"], "refused")
        self.assertIn(NOT_FOUND_MESSAGE, kwargs["embed"].fields[0].value)
        self.assertNotIsInstance(kwargs["view"], FriendIdReentryView)
        interaction.followup.send.assert_not_awaited()

    async def test_not_found_never_reaches_signup_button(self) -> None:
        with mock_patch("discordbot.components.base.signup_button") as signup:
            await self._press(dict(TENTATIVE_NOT_FOUND))
        signup.assert_not_called()

    async def test_already_tentative_replies_privately(self) -> None:
        interaction, respond, _ = await self._press(
            {"action": "already_tentative", "message": "Already tentative."}
        )
        self.assertEqual(respond.await_args.kwargs["content"], "❌ Already tentative.")
        interaction.response.send_message.assert_not_awaited()

    async def test_unknown_action_replies_with_stale_message(self) -> None:
        interaction, _, _ = await self._press({"action": "position_set"})
        interaction.followup.send.assert_awaited_once_with(
            STALE_SIGNUP_MESSAGE, ephemeral=True
        )


class SignupModalFriendIdTest(IsolatedAsyncioTestCase):
    MODALS = SignupModalDeferTest.MODALS

    async def _submit(
        self, module: str, modal_cls: type, result: dict[str, object]
    ) -> tuple[MagicMock, AsyncMock]:
        modal = modal_cls(event_id=9, prefill={}, config={})
        interaction = _component_interaction()
        respond, base_respond, shared_respond = _patch_respond()
        with (
            mock_patch(
                f"discordbot.components.{module}.signup_modal_submit",
                return_value=result,
            ),
            base_respond,
            shared_respond,
            mock_patch(
                f"discordbot.components.{module}.discord_log_context",
                _fake_log_context,
            ),
        ):
            await modal.on_submit(interaction)
        return interaction, respond

    async def test_not_found_branches_to_reentry_helper(self) -> None:
        for module, modal_cls in self.MODALS:
            with self.subTest(module=module):
                interaction, respond = await self._submit(
                    module, modal_cls, dict(NOT_FOUND)
                )
                kwargs = respond.await_args.kwargs
                self.assertIn(NOT_FOUND_MESSAGE, kwargs["embed"].fields[0].value)
                self.assertIsInstance(kwargs["view"], FriendIdReentryView)
                self.assertEqual(
                    kwargs["view"].children[0].custom_id, "signup_friend_id_retry:9"
                )
                _assert_private(self, interaction)

    async def test_signed_up_reply_carries_notice(self) -> None:
        for module, modal_cls in self.MODALS:
            with self.subTest(module=module):
                _, respond = await self._submit(
                    module,
                    modal_cls,
                    {"action": "signed_up", "status": "approved", "notice": NOTICE},
                )
                self.assertTrue(
                    respond.await_args.kwargs["content"].endswith(f"⚠️ {NOTICE}")
                )


class RankFlowNoticeTest(IsolatedAsyncioTestCase):
    async def test_battle_cup_signup_carries_notice(self) -> None:
        view = RankDetailsView(event_id=42, rank_status="never")
        select = next(c for c in view.children if isinstance(c, BattleCupTierSelect))
        select._values = ["3"]
        interaction = _component_interaction()
        with (
            mock_patch(
                "discordbot.components.dota.battle_cup_submit",
                return_value={
                    "action": "signed_up",
                    "status": "approved",
                    "notice": NOTICE,
                },
            ),
            mock_patch(
                "discordbot.components.dota.discord_log_context", _fake_log_context
            ),
        ):
            await select.callback(interaction)
        content = interaction.edit_original_response.await_args.kwargs["content"]
        self.assertTrue(content.endswith(f"⚠️ {NOTICE}"))

    async def test_star_select_signup_carries_notice(self) -> None:
        view = RankDetailsView(
            event_id=42, rank_status="active", selected_medal="Archon"
        )
        star = next(c for c in view.children if isinstance(c, StarSelect))
        star._values = ["2"]
        interaction = _component_interaction()
        with (
            mock_patch(
                "discordbot.components.dota.rank_medal_select",
                return_value={
                    "action": "signed_up",
                    "status": "approved",
                    "notice": NOTICE,
                },
            ),
            mock_patch(
                "discordbot.components.dota.discord_log_context", _fake_log_context
            ),
        ):
            await star.callback(interaction)
        content = interaction.edit_original_response.await_args.kwargs["content"]
        self.assertTrue(content.endswith(f"⚠️ {NOTICE}"))

    async def test_screenshot_signup_carries_notice(self) -> None:
        modal = ScreenshotUploadModal(event_id=42, screenshot_type="rank")
        interaction = _component_interaction()
        interaction.data = {"resolved": {}}
        with (
            mock_patch(
                "discordbot.components.base.screenshot_upload",
                return_value={
                    "success": True,
                    "signed_up": True,
                    "message": "Screenshot uploaded!",
                    "notice": NOTICE,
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
            await modal.on_submit(interaction)
        self.assertEqual(
            respond.await_args.kwargs["content"],
            f"✅ Screenshot uploaded!\n⚠️ {NOTICE}",
        )
