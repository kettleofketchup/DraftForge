"""Shared, game-agnostic Discord components for event signup.

Game-agnostic RSVP buttons, the screenshot-upload infra, the modal-v2 sender,
and the shared friend-id field helper live here. Per-game UI lives in the
sibling modules (``dota.py``, ``deadlock.py``, ``default.py``); the provider
registry is in ``registry.py``.

Business logic lives in events/discord (handle_signup_button, etc.), reached
over HTTP via discordbot.internal_client.signup_actions.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol, runtime_checkable

import discord
from asgiref.sync import sync_to_async
from discord import ui
from discord.http import MultipartParameters
from discord.webhook.async_ import async_context
from django.conf import settings

from app.models import GameType
from discordbot.custom_ids import (
    CustomId,
    DeclineId,
    NotifyId,
    ScreenshotFileId,
    ScreenshotUploadId,
    ScreenshotUrlId,
    SignupFriendId,
    SignupFriendIdRetryId,
    SignupId,
    TentativeId,
)
from discordbot.internal_client.signup_actions import (
    decline_button,
    notify_button,
    screenshot_upload,
    signup_button,
    tentative_button,
)
from discordbot.log_context import InteractionContext, discord_log_context
from discordbot.screenshot_tips import SCREENSHOT_TIPS
from discordbot.signup_responses import (
    refusal_reply,
    respond_to_refusal,
    respond_to_signed_up,
    respond_to_signup_user,
)
from events.eligibility_contract.reasons import ReasonCode
from events.schemas import STALE_MODAL_MESSAGE
from telemetry.logging import get_logger

log = get_logger(__name__)

SITE_URL = getattr(settings, "SITE_URL", "")
IS_COMPONENTS_V2 = 1 << 15  # 32768


async def send_modal_v2(interaction: discord.Interaction, modal: ui.Modal) -> None:
    """Send a modal with IS_COMPONENTS_V2 flag for Label + Select support.

    discord.py's send_modal doesn't set the V2 flag, so Label-wrapped
    String Selects in modals get rejected. This helper sends the modal
    response manually with the flag included.
    """
    adapter = async_context.get()
    http = interaction._state.http

    payload = modal.to_dict()
    payload["flags"] = IS_COMPONENTS_V2

    data = {
        "type": discord.InteractionResponseType.modal.value,
        "data": payload,
    }

    params = MultipartParameters(payload=data, multipart=None, files=None)

    await adapter.create_interaction_response(
        interaction.id,
        interaction.token,
        session=interaction._session,
        proxy=http.proxy,
        proxy_auth=http.proxy_auth,
        params=params,
    )

    if not modal.is_finished():
        interaction._state.store_view(modal)
    interaction.response._response_type = discord.InteractionResponseType.modal


DOTA_FRIEND_ID_PLACEHOLDER = "Your Friend ID (number from your Dotabuff URL)"
STEAM_FRIEND_ID_PLACEHOLDER = "Your Steam Friend Code (Friends > Add a Friend)"


def build_friend_id_input(
    event_id: int,
    prefill: dict,
    required: bool,
    *,
    game_type: GameType | None,
) -> ui.TextInput | None:
    """Shared Steam Friend ID field; returns None when already known or not required."""
    if not required or prefill.get("friend_id"):
        return None
    placeholder = (
        DOTA_FRIEND_ID_PLACEHOLDER
        if game_type == GameType.DOTA2
        else STEAM_FRIEND_ID_PLACEHOLDER
    )
    return ui.TextInput(
        label="Steam Friend ID",
        placeholder=placeholder,
        custom_id=SignupFriendId(event_id=event_id).encode(),
        required=True,
        max_length=20,
        style=discord.TextStyle.short,
        default=str(prefill.get("friend_id", "")),
    )


STALE_SIGNUP_MESSAGE = f"❌ {STALE_MODAL_MESSAGE}"


async def send_unexpected_modal_result(interaction: discord.Interaction) -> None:
    """Reply to a signup-modal result this modal has no branch for.

    Defensive catch-all. The backend already rejects a modal whose game no
    longer matches the event (``handle_signup_modal_submit`` returns an
    ``error`` with ``STALE_MODAL_MESSAGE``), so this fires only on protocol
    drift between bot and backend builds, such as a new action this modal
    does not know. Without a reply the interaction is never ACKed and the
    user sees "Something went wrong".
    """
    if interaction.response.is_done():
        await interaction.followup.send(STALE_SIGNUP_MESSAGE, ephemeral=True)
        return
    await interaction.response.send_message(STALE_SIGNUP_MESSAGE, ephemeral=True)


async def send_modal_error(interaction: discord.Interaction, message: str) -> None:
    """Reply with an error, through followup once the modal has deferred."""
    if interaction.response.is_done():
        await interaction.followup.send(f"❌ {message}", ephemeral=True)
        return
    await interaction.response.send_message(f"❌ {message}", ephemeral=True)


def with_notice(text: str, notice: str | None) -> str:
    """Append the unconfirmed Friend ID notice to a success reply."""
    return f"{text}\n⚠️ {notice}" if notice else text


def friend_id_not_found(result: Mapping[str, Any]) -> bool:
    """A refusal because Steam has no account with the member's Friend ID."""
    return result.get("action") == "refused" and any(
        reason.get("code") == ReasonCode.STEAM_ACCOUNT_NOT_FOUND
        for reason in result.get("reasons") or []
    )


def offers_friend_id_reentry(result: Mapping[str, Any]) -> bool:
    """A not-found Friend ID refusal that carries a signup modal to reopen."""
    return friend_id_not_found(result) and bool(result.get("modal_config"))


def friend_id_reentry_view(
    result: Mapping[str, Any], event_id: int, links: discord.ui.View | None = None
) -> FriendIdReentryView:
    """The re-entry button, followed by any fix links from the refusal."""
    view = FriendIdReentryView(
        event_id,
        result.get("game_type"),
        result.get("prefill") or {"friend_id": ""},
        result.get("modal_config") or {},
    )
    for item in links.children if links is not None else ():
        view.add_item(item)
    return view


async def respond_to_signup_refusal(
    interaction: discord.Interaction,
    result: Mapping[str, Any],
    *,
    event_id: int,
) -> None:
    """Privately explain a refusal; a not-found Friend ID also gets re-entry."""
    if not offers_friend_id_reentry(result):
        await respond_to_refusal(interaction, result, event_id=event_id)
        return
    reply = refusal_reply(result, event_id=event_id)
    await respond_to_signup_user(
        interaction,
        event_id=event_id,
        result="refused",
        content=reply.content,
        embed=reply.embed,
        view=friend_id_reentry_view(result, event_id, reply.view),
    )


async def send_modal_followup(
    interaction: discord.Interaction, result: Mapping[str, Any], *, event_id: int
) -> None:
    """A deferred Sign Up that needs the modal: a button that opens it."""
    view = friend_id_reentry_view(result, event_id)
    content = f"ℹ️ {result.get('message') or ''}"
    if interaction.response.is_done():
        view.message = await interaction.followup.send(
            content, view=view, ephemeral=True, wait=True
        )
        return
    await interaction.response.send_message(content, view=view, ephemeral=True)
    view.origin = interaction


async def open_signup_modal(
    interaction: discord.Interaction,
    event_id: int,
    game_type: int | None,
    prefill: dict[str, Any],
    config: dict[str, Any],
) -> None:
    # local: cycle: registry -> base
    from discordbot.components.registry import get_component_provider

    provider = get_component_provider(game_type)
    modal = provider.build_signup_modal(event_id, prefill, config)
    await send_modal_v2(interaction, modal)


async def reply_to_signup_button(
    interaction: discord.Interaction,
    event_id: int,
    result: dict[str, Any],
    ctx: InteractionContext,
) -> None:
    """Act on a ``signup_button`` result; ``confirm_signup`` defers and calls again."""
    if result.get("action") == "confirm_signup":
        await interaction.response.defer(ephemeral=True, thinking=True)
        result = await sync_to_async(signup_button, thread_sensitive=False)(
            event_id=event_id,
            discord_user_id=str(interaction.user.id),
            discord_username=interaction.user.name,
            deferred=True,
        )
        ctx.set_outcome(result.get("action") or "unknown")
        ctx.add(deferred=True)

    action = result.get("action")
    if action == "signed_up":
        await respond_to_signed_up(interaction, result, event_id=event_id)
    elif action == "refused":
        await respond_to_signup_refusal(interaction, result, event_id=event_id)
    elif action == "needs_modal" and not interaction.response.is_done():
        await open_signup_modal(
            interaction,
            event_id,
            result.get("game_type"),
            result.get("prefill") or {},
            result.get("modal_config") or {},
        )
    elif action == "needs_modal_followup":
        await send_modal_followup(interaction, result, event_id=event_id)
    elif action == "error":
        await send_modal_error(interaction, result.get("message") or "")
    else:
        await send_unexpected_modal_result(interaction)


@runtime_checkable
class GameComponentProvider(Protocol):
    """UI-layer provider protocol (stateless singleton, no ORM).

    Counterpart in the logic layer: ``events.discord.providers`` handlers.
    See ``registry.py`` for the "Adding a game type" checklist.
    """

    bare_select_ids: tuple[type[CustomId], ...]

    def build_signup_modal(
        self, event_id: int, prefill: dict, config: dict
    ) -> ui.Modal: ...

    async def dispatch_bare_select(
        self, interaction: discord.Interaction, cid: CustomId
    ) -> None: ...


class EventSignupView(ui.View):
    """Persistent view attached to event announcement messages.

    Components:
    - Sign Up button (green)
    - Notify Me button (grey, only if event has a repeater)
    - View Event button (link to site)
    """

    def __init__(
        self,
        event_id: int,
        has_repeater: bool = False,
        site_url: str | None = None,
    ) -> None:
        super().__init__(timeout=None)  # Persistent

        # Sign Up button
        self.add_item(SignupButton(event_id))

        # Notify Me — only for repeater events
        if has_repeater:
            self.add_item(NotifyButton(event_id))

        # View Event — link button (no custom_id, opens URL)
        url = site_url or SITE_URL
        if url:
            self.add_item(
                ui.Button(
                    label="View Event",
                    style=discord.ButtonStyle.link,
                    url=f"{url}/events/{event_id}/",
                    emoji="\U0001f517",
                )
            )


class SignupButton(ui.Button):
    """Green 'Sign Up' button. custom_id='event_signup:{event_id}'"""

    def __init__(self, event_id: int) -> None:
        super().__init__(
            label="Sign Up",
            style=discord.ButtonStyle.success,
            custom_id=SignupId(event_id=event_id).encode(),
            emoji="✅",
        )
        self.event_id = event_id

    async def callback(self, interaction: discord.Interaction) -> None:
        async with discord_log_context(
            interaction,
            custom_id=self.custom_id,
            event_id=self.event_id,
        ) as ctx:
            result = await sync_to_async(signup_button, thread_sensitive=False)(
                event_id=self.event_id,
                discord_user_id=str(interaction.user.id),
                discord_username=interaction.user.name,
            )
            ctx.set_outcome(result["action"])
            await reply_to_signup_button(interaction, self.event_id, result, ctx)


class FriendIdReentryView(ui.View):
    """Ephemeral or DM prompt to re-enter a Friend ID Steam could not find."""

    def __init__(
        self,
        event_id: int,
        game_type: int | None = None,
        prefill: dict[str, Any] | None = None,
        modal_config: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(timeout=300)
        self.message: discord.Message | None = None
        self.origin: discord.Interaction | None = None
        self.add_item(FriendIdReentryButton(event_id, game_type, prefill, modal_config))

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True  # type: ignore[attr-defined]
        try:
            if self.message is not None:
                await self.message.edit(view=self)
            elif self.origin is not None:
                await self.origin.edit_original_response(view=self)
        except discord.HTTPException:
            log.info(
                "friend_id_reentry_disable_failed",
                system="discord",
                subsystem="interaction",
                exc_info=True,
            )


class FriendIdReentryButton(ui.Button):
    """Reopens the signup modal with an empty Friend ID field."""

    def __init__(
        self,
        event_id: int,
        game_type: int | None = None,
        prefill: dict[str, Any] | None = None,
        modal_config: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            label="Re-enter Friend ID",
            style=discord.ButtonStyle.primary,
            custom_id=SignupFriendIdRetryId(event_id=event_id).encode(),
        )
        self.event_id = event_id
        self.game_type = game_type
        self.prefill = prefill or {"friend_id": ""}
        self.modal_config = modal_config or {}

    async def callback(self, interaction: discord.Interaction) -> None:
        async with discord_log_context(
            interaction, custom_id=self.custom_id, event_id=self.event_id
        ) as ctx:
            if interaction.response.is_done():
                log.warning(
                    "friend_id_reentry_already_acknowledged",
                    system="discord",
                    subsystem="interaction",
                )
                ctx.set_outcome("already_acknowledged")
                return
            result = await sync_to_async(signup_button, thread_sensitive=False)(
                event_id=self.event_id,
                discord_user_id=str(interaction.user.id),
                discord_username=interaction.user.name,
            )
            ctx.set_outcome(result.get("action") or "unknown")
            if not friend_id_not_found(result):
                await reply_to_signup_button(interaction, self.event_id, result, ctx)
                return
            ctx.set_outcome("modal_sent")
            game_type = result.get("game_type")
            await open_signup_modal(
                interaction,
                self.event_id,
                self.game_type if game_type is None else game_type,
                result.get("prefill") or self.prefill,
                result.get("modal_config") or self.modal_config,
            )


class NotifyButton(ui.Button):
    """Grey 'Notify Me' button. custom_id='event_notify:{event_id}'"""

    def __init__(self, event_id: int) -> None:
        super().__init__(
            label="Notify Me for Future Events",
            style=discord.ButtonStyle.secondary,
            custom_id=NotifyId(event_id=event_id).encode(),
            emoji="\U0001f514",
        )
        self.event_id = event_id

    async def callback(self, interaction: discord.Interaction) -> None:
        async with discord_log_context(
            interaction, custom_id=self.custom_id, event_id=self.event_id
        ) as ctx:
            result = await sync_to_async(notify_button, thread_sensitive=False)(
                event_id=self.event_id,
                discord_user_id=str(interaction.user.id),
            )
            ctx.set_outcome("subscribed" if result["subscribed"] else "unsubscribed")

            if result["subscribed"]:
                await interaction.response.send_message(
                    "\U0001f514 You'll be notified about future events in this series!",
                    ephemeral=True,
                )
            else:
                await interaction.response.send_message(
                    "\U0001f515 Notifications turned off for this series.",
                    ephemeral=True,
                )


class TentativeButton(ui.Button):
    """Grey 'Tentative' button. custom_id='event_tentative:{event_id}'"""

    def __init__(self, event_id: int) -> None:
        super().__init__(
            label="Tentative",
            style=discord.ButtonStyle.secondary,
            custom_id=TentativeId(event_id=event_id).encode(),
            emoji="❓",
        )
        self.event_id = event_id

    async def callback(self, interaction: discord.Interaction) -> None:
        async with discord_log_context(
            interaction, custom_id=self.custom_id, event_id=self.event_id
        ) as ctx:
            await interaction.response.defer(ephemeral=True, thinking=True)
            result = await sync_to_async(tentative_button, thread_sensitive=False)(
                event_id=self.event_id,
                discord_user_id=str(interaction.user.id),
                discord_username=interaction.user.name,
            )
            ctx.set_outcome(result["action"])

            if result["action"] == "tentative":
                await respond_to_signup_user(
                    interaction,
                    event_id=self.event_id,
                    result="tentative",
                    content=with_notice(
                        "❓ Marked as tentative. We'll count you as interested!",
                        result.get("notice"),
                    ),
                )
            elif result["action"] in ("refused", "already_tentative"):
                await respond_to_signup_refusal(
                    interaction, result, event_id=self.event_id
                )
            elif result["action"] == "error":
                await interaction.followup.send(
                    result.get("message") or "Something went wrong.",
                    ephemeral=True,
                )
            else:
                await send_unexpected_modal_result(interaction)


class DeclineButton(ui.Button):
    """Grey 'Decline' button. custom_id='event_decline:{event_id}'"""

    def __init__(self, event_id: int) -> None:
        super().__init__(
            label="Decline",
            style=discord.ButtonStyle.secondary,
            custom_id=DeclineId(event_id=event_id).encode(),
        )
        self.event_id = event_id

    async def callback(self, interaction: discord.Interaction) -> None:
        async with discord_log_context(
            interaction, custom_id=self.custom_id, event_id=self.event_id
        ) as ctx:
            result = await sync_to_async(decline_button, thread_sensitive=False)(
                event_id=self.event_id,
                discord_user_id=str(interaction.user.id),
                discord_username=interaction.user.name,
            )
            ctx.set_outcome(result["action"])

            if result["action"] == "declined":
                await respond_to_signup_user(
                    interaction,
                    event_id=self.event_id,
                    result="declined",
                    content="You've declined the event.",
                )
            else:
                await interaction.response.send_message(
                    result.get("message", "Something went wrong."), ephemeral=True
                )


# ---------------------------------------------------------------------------
# Screenshot upload flow (V2 modals)
#
# Dota-only today: the backend endpoint (handle_screenshot_upload) is gated on
# DotaHandler. It lives here, not in dota.py, because the button and modal are
# routed generically and carry no game-specific UI.
# ---------------------------------------------------------------------------

SCREENSHOT_EXAMPLE_URLS = {
    "rank": "https://assets.kettle.sh/draftforge/discord/rank/dota2/dota2_rank.png",
    "battlecup": "https://assets.kettle.sh/draftforge/discord/rank/dota2/battlecup_ticket.png",
}


class ScreenshotUploadPromptView(ui.View):
    """Ephemeral prompt with Upload Screenshot button."""

    def __init__(self, event_id: int, screenshot_type: str) -> None:
        super().__init__(timeout=300)
        self.event_id = event_id
        self.screenshot_type = screenshot_type
        self.example_url = SCREENSHOT_EXAMPLE_URLS.get(screenshot_type, "")
        self.add_item(ScreenshotUploadButton(event_id, screenshot_type))


class ScreenshotUploadButton(ui.Button):
    """Button that opens the screenshot upload modal."""

    def __init__(self, event_id: int, screenshot_type: str) -> None:
        label = (
            "Upload MMR Screenshot"
            if screenshot_type == "rank"
            else "Upload Battle Cup Screenshot"
        )
        super().__init__(
            label=label,
            style=discord.ButtonStyle.primary,
            custom_id=ScreenshotUploadId(
                event_id=event_id, screenshot_type=screenshot_type
            ).encode(),
            emoji="\U0001f4f8",
        )
        self.event_id = event_id
        self.screenshot_type = screenshot_type

    async def callback(self, interaction: discord.Interaction) -> None:
        async with discord_log_context(
            interaction, custom_id=self.custom_id, event_id=self.event_id
        ) as ctx:
            if interaction.response.is_done():
                log.warning(
                    "screenshot_upload_already_acknowledged",
                    system="discord",
                    subsystem="interaction",
                )
                ctx.set_outcome("already_acknowledged")
                return
            modal = ScreenshotUploadModal(self.event_id, self.screenshot_type)
            ctx.set_outcome("modal_sent")
            ctx.add(screenshot_type=self.screenshot_type)
            await send_modal_v2(interaction, modal)


class ScreenshotUploadModal(ui.Modal):
    """V2 modal with TextDisplay (example + tips) and FileUpload or URL fallback."""

    def __init__(self, event_id: int, screenshot_type: str) -> None:
        self.event_id = event_id
        self.screenshot_type = screenshot_type

        title = (
            "Upload MMR Screenshot"
            if screenshot_type == "rank"
            else "Upload Battle Cup Screenshot"
        )
        super().__init__(title=title)

        example_url = SCREENSHOT_EXAMPLE_URLS.get(screenshot_type, "")

        # Show example + tips (only TextDisplay type 10 is allowed in modals, not MediaGallery)
        if hasattr(ui, "TextDisplay"):
            label = "MMR" if screenshot_type == "rank" else "Battle Cup ticket"
            self.add_item(
                ui.TextDisplay(
                    content=f"**Example {label} screenshot:**\n{example_url}\n\n{SCREENSHOT_TIPS}"
                )
            )

        # Add FileUpload if available, otherwise fall back to TextInput for URL
        if hasattr(ui, "FileUpload"):
            self.file_upload = ui.FileUpload(
                custom_id=ScreenshotFileId(
                    event_id=event_id, screenshot_type=screenshot_type
                ).encode(),
            )
            self.add_item(ui.Label(text="Screenshot", component=self.file_upload))
            self.url_input = None
        else:
            self.file_upload = None
            self.url_input = ui.TextInput(
                label="Catbox Link",
                placeholder="https://files.catbox.moe/abc123.png",
                custom_id=ScreenshotUrlId(
                    event_id=event_id, screenshot_type=screenshot_type
                ).encode(),
                required=True,
                style=discord.TextStyle.short,
            )
            self.add_item(self.url_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        async with discord_log_context(
            interaction,
            custom_id=ScreenshotUploadId(
                event_id=self.event_id, screenshot_type=self.screenshot_type
            ).encode(),
            event_id=self.event_id,
            tags=["events", "signup"],
        ) as ctx:
            if self.file_upload and interaction.data.get("resolved", {}).get("files"):
                files = interaction.data["resolved"]["files"]
                attachment_url = list(files.values())[0].get("url", "") if files else ""
            elif self.url_input:
                attachment_url = self.url_input.value
            else:
                attachment_url = ""

            result = await sync_to_async(screenshot_upload, thread_sensitive=False)(
                event_id=self.event_id,
                discord_user_id=str(interaction.user.id),
                screenshot_type=self.screenshot_type,
                attachment_url=attachment_url,
            )
            ctx.set_outcome(
                "refused"
                if result.get("action") == "refused"
                else "signed_up"
                if result.get("signed_up")
                else "screenshot_saved"
                if result.get("success")
                else "error"
            )
            ctx.add(screenshot_type=self.screenshot_type)

            if result.get("action") == "refused":
                await respond_to_signup_refusal(
                    interaction, result, event_id=self.event_id
                )
            elif result.get("success"):
                if result.get("signed_up"):
                    await respond_to_signed_up(
                        interaction,
                        result,
                        event_id=self.event_id,
                        text=result.get("message")
                        or "Screenshot uploaded! You are signed up.",
                    )
                else:
                    await respond_to_signup_user(
                        interaction,
                        event_id=self.event_id,
                        result="screenshot_saved",
                        content=f"✅ {result.get('message', 'Screenshot saved.')}",
                    )
            else:
                await interaction.response.send_message(
                    f"❌ {result.get('message', 'Upload failed.')}",
                    ephemeral=True,
                )

    async def on_error(
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        async with discord_log_context(
            interaction,
            custom_id=ScreenshotUploadId(
                event_id=self.event_id, screenshot_type=self.screenshot_type
            ).encode(),
            event_id=self.event_id,
            tags=["events", "signup"],
        ):
            try:
                if not interaction.response.is_done():
                    await interaction.response.send_message(
                        "❌ Something went wrong.",
                        ephemeral=True,
                    )
                else:
                    await interaction.followup.send(
                        "❌ Something went wrong.",
                        ephemeral=True,
                    )
            finally:
                raise error
