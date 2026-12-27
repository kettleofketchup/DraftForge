"""Discord bot client with slash commands."""

import asyncio
import sys
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import discord
from asgiref.sync import sync_to_async
from discord import app_commands
from discord.ext import tasks
from django.conf import settings

from discordbot.interaction_router import route_component_interaction
from discordbot.internal_client.bot_actions import (
    check_site_admin,
    create_legacy_event,
    reaction_cancel,
    reaction_signup,
    remove_legacy_rsvp,
    set_legacy_rsvp,
)
from discordbot.internal_client.membership_sync import MembershipSyncClient
from discordbot.membership.feed import MembershipFeed
from discordbot.membership.hint import member_hint
from discordbot.reaction_friend_id import dm_reaction_friend_id_result
from discordbot.schemas import ReactionResponse
from discordbot.voice_feed import VoiceFeed
from notifications.interaction import ReactionRecipient, reply_to_reaction
from notifications.signup_replies import (
    event_fallback,
    reaction_reachability_reply,
    reaction_reply,
)
from telemetry.logging import get_logger

log = get_logger(__name__)


def is_site_admin() -> Callable[..., Any]:
    """Check if user is an admin via the internal API.

    The bot has no DB mount in production, so this MUST go over HTTP. The
    backend distinguishes "not linked" (no CustomUser row) from "not staff"
    so we can preserve the original CheckFailure messaging.
    """

    async def predicate(interaction: discord.Interaction) -> bool:
        result = await sync_to_async(check_site_admin, thread_sensitive=False)(
            discord_user_id=str(interaction.user.id),
        )
        if result.get("error"):
            raise app_commands.CheckFailure(
                "Admin check unavailable; please try again later."
            )
        if not result.get("is_linked"):
            raise app_commands.CheckFailure(
                "Your Discord account is not linked to the site."
            )
        if not result.get("is_admin"):
            raise app_commands.CheckFailure("You are not a site admin.")
        return True

    return app_commands.check(predicate)


RSVP_EMOJIS = {
    "✅": "yes",
    "❓": "maybe",
    "❌": "no",
}


class KettleBot(discord.Client):
    """Discord bot for DTX gaming organization."""

    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.reactions = True
        intents.members = True
        intents.message_content = True
        intents.voice_states = True

        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.guild_id = settings.DISCORD_GUILD_ID
        self.voice_feed = VoiceFeed(self)
        self.membership_feed: MembershipFeed = MembershipFeed(
            self, MembershipSyncClient()
        )
        self._voice_worker_task: asyncio.Task[None] | None = None

    async def setup_hook(self) -> None:
        """Called when bot is ready to sync commands."""
        guild = discord.Object(id=self.guild_id)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        log.info(
            "commands_synced", system="discord", subsystem="bot", guild_id=self.guild_id
        )
        self._voice_worker_task = asyncio.create_task(self.voice_feed.worker())
        self.voice_snapshot_loop.start()
        if not settings.TEST:
            self.membership_feed.start()

    @tasks.loop(seconds=60)
    async def voice_snapshot_loop(self) -> None:
        try:
            self.voice_feed.enqueue_snapshot()
        except Exception:
            log.exception("voice_snapshot_failed", system="discord", subsystem="voice")

    @voice_snapshot_loop.before_loop
    async def _before_voice_snapshot_loop(self) -> None:
        await self.wait_until_ready()

    async def _resync_voice(self) -> None:
        self.voice_feed.mark_connected()
        await self.voice_feed.refresh_watched(force=True)
        self.voice_feed.enqueue_snapshot()

    async def on_ready(self) -> None:
        """Called when bot successfully connects."""
        log.info(
            "bot_connected",
            system="discord",
            subsystem="bot",
            discord_user_id=str(self.user.id),
            discord_username=str(self.user),
        )
        log.info(
            "bot_guild_count", system="discord", subsystem="bot", count=len(self.guilds)
        )
        await self._resync_voice()
        if not settings.TEST:
            await self.membership_feed.on_ready()

    async def on_resumed(self) -> None:
        await self._resync_voice()
        if not settings.TEST:
            await self.membership_feed.on_resumed()

    async def on_disconnect(self) -> None:
        self.voice_feed.mark_disconnected()
        await self.membership_feed.on_disconnect()

    async def on_guild_join(self, guild: discord.Guild) -> None:
        if not settings.TEST:
            await self.membership_feed.on_guild_available(guild)

    async def on_guild_available(self, guild: discord.Guild) -> None:
        if not settings.TEST:
            await self.membership_feed.on_guild_available(guild)

    async def on_guild_unavailable(self, guild: discord.Guild) -> None:
        await self.membership_feed.on_guild_unavailable(guild)

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        await self.membership_feed.on_guild_remove(guild)

    async def on_member_join(self, member: discord.Member) -> None:
        if not settings.TEST:
            self.membership_feed.on_member_join(member)

    async def on_raw_member_remove(self, payload: discord.RawMemberRemoveEvent) -> None:
        if not settings.TEST:
            self.membership_feed.on_raw_member_remove(payload)

    async def on_member_ban(self, guild: discord.Guild, user: discord.User) -> None:
        if not settings.TEST:
            self.membership_feed.on_member_ban(guild, user)

    async def close(self) -> None:
        try:
            await self.membership_feed.close()
        finally:
            self.voice_snapshot_loop.cancel()
            if self._voice_worker_task is not None:
                self._voice_worker_task.cancel()
                await asyncio.gather(self._voice_worker_task, return_exceptions=True)
            await super().close()

    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        self.voice_feed.on_voice_state_update(member, before, after)

    async def _send_reaction_feedback(
        self, recipient: ReactionRecipient, result: ReactionResponse
    ) -> None:
        """Best-effort private reasons for a refused or pending reaction RSVP.

        A plain signup gets a DM only when it is the event's reachability check.
        """
        try:
            feedback = reaction_reply(result)
            if feedback is None:
                reachability = reaction_reachability_reply(result)
                feedback = None if reachability is None else ("signed_up", reachability)
            if feedback is None or result.event_id is None:
                return
            outcome, reply = feedback
            await reply_to_reaction(
                recipient,
                event=result.event or event_fallback(result.event_id),
                result=outcome,
                reply=reply,
            )
        except Exception:
            log.exception(
                "reaction_signup_feedback_failed",
                system="discord",
                subsystem="bot",
                discord_user_id=recipient.discord_user_id,
                attempt_id=recipient.attempt_id,
            )

    async def on_raw_reaction_add(
        self, payload: discord.RawReactionActionEvent
    ) -> None:
        """Track RSVP when user reacts."""
        if payload.user_id == self.user.id:
            return

        emoji = str(payload.emoji)

        # New events system: ✅ = signup, ❌ = cancel
        if emoji == "✅":
            attempt_id = str(uuid4())
            result = await sync_to_async(reaction_signup, thread_sensitive=False)(
                discord_message_id=str(payload.message_id),
                discord_user_id=str(payload.user_id),
                attempt_id=attempt_id,
                **member_hint(payload.member, payload.guild_id),
            )
            if result.success or result.detail != "not_event_message":
                log.info(
                    "reaction_signup",
                    system="discord",
                    subsystem="bot",
                    discord_user_id=str(payload.user_id),
                    attempt_id=attempt_id,
                    success=result.success,
                    reason=result.detail,
                )
                if not await dm_reaction_friend_id_result(payload.member, result):
                    await self._send_reaction_feedback(
                        ReactionRecipient(
                            discord_user_id=str(payload.user_id),
                            source_message_id=str(payload.message_id),
                            attempt_id=attempt_id,
                        ),
                        result,
                    )
                return
            # Fall through to old ScheduledEvent RSVP system

        if emoji == "❌":
            result = await sync_to_async(reaction_cancel, thread_sensitive=False)(
                discord_message_id=str(payload.message_id),
                discord_user_id=str(payload.user_id),
            )
            detail = result.get("detail") or ""
            if result.get("success"):
                log.info(
                    "reaction_cancel",
                    system="discord",
                    subsystem="bot",
                    discord_user_id=str(payload.user_id),
                )
                return
            elif detail != "not_event_message":
                log.info(
                    "reaction_cancel_skipped",
                    system="discord",
                    subsystem="bot",
                    discord_user_id=str(payload.user_id),
                    reason=detail,
                )
                return

        # Legacy ScheduledEvent RSVP system
        if emoji not in RSVP_EMOJIS:
            return

        await self._handle_rsvp(payload, RSVP_EMOJIS[emoji])

    async def on_raw_reaction_remove(
        self, payload: discord.RawReactionActionEvent
    ) -> None:
        """Remove RSVP when user removes reaction."""
        emoji = str(payload.emoji)

        # New events system: removing ✅ = cancel signup
        if emoji == "✅":
            result = await sync_to_async(reaction_cancel, thread_sensitive=False)(
                discord_message_id=str(payload.message_id),
                discord_user_id=str(payload.user_id),
            )
            detail = result.get("detail") or ""
            if result.get("success"):
                log.info(
                    "reaction_remove_cancel",
                    system="discord",
                    subsystem="bot",
                    discord_user_id=str(payload.user_id),
                )
                return
            elif detail != "not_event_message":
                return

        # Legacy ScheduledEvent RSVP system
        if emoji not in RSVP_EMOJIS:
            return

        await self._remove_rsvp(payload)

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        """Route component and modal interactions to event signup handlers."""
        custom_id = interaction.data.get("custom_id", "") if interaction.data else ""

        if interaction.type == discord.InteractionType.component:
            await route_component_interaction(interaction, custom_id)
        # Modal submissions are auto-dispatched by discord.py to Modal.on_submit

    async def _handle_rsvp(
        self, payload: discord.RawReactionActionEvent, status: str
    ) -> None:
        """Create/update an RSVP record for a legacy ScheduledEvent."""
        guild = self.get_guild(payload.guild_id)
        member = guild.get_member(payload.user_id) if guild else None
        username = member.display_name if member else f"User {payload.user_id}"

        result = await sync_to_async(set_legacy_rsvp, thread_sensitive=False)(
            discord_message_id=str(payload.message_id),
            discord_user_id=str(payload.user_id),
            status=status,
            discord_username=username,
        )
        if result.get("success"):
            log.info(
                "rsvp_set",
                system="discord",
                subsystem="bot",
                discord_user_id=str(payload.user_id),
                discord_username=username,
                rsvp_status=status,
                event_name=result.get("event_name"),
            )

    async def _remove_rsvp(self, payload: discord.RawReactionActionEvent) -> None:
        """Remove a legacy ScheduledEvent RSVP record."""
        result = await sync_to_async(remove_legacy_rsvp, thread_sensitive=False)(
            discord_message_id=str(payload.message_id),
            discord_user_id=str(payload.user_id),
        )
        if result.get("success"):
            log.info(
                "rsvp_removed",
                system="discord",
                subsystem="bot",
                discord_user_id=str(payload.user_id),
                event_name=result.get("event_name"),
            )


bot = KettleBot()


@bot.tree.command(name="roles", description="Set your Dota 2 position preferences")
async def roles_command(interaction: discord.Interaction) -> None:
    """Links user to DTX website for role selection."""
    site_url = getattr(settings, "SITE_URL", "https://localhost")
    url = f"{site_url}/profile?discord_id={interaction.user.id}"

    embed = discord.Embed(
        title="Set Your Roles",
        description=f"[Click here to set your position preferences]({url})",
        color=0x5865F2,
    )
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="event", description="Create a new event (Admin only)")
@is_site_admin()
async def event_command(
    interaction: discord.Interaction,
    name: str,
    description: str,
) -> None:
    """Admin command to create event from Discord."""
    result = await sync_to_async(create_legacy_event, thread_sensitive=False)(
        name=name,
        description=description,
        channel_id=str(interaction.channel_id),
    )
    if not result.get("success"):
        await interaction.response.send_message(
            f"Failed to create event: {result.get('error') or 'unknown error'}",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(
        f"Event '{name}' created! It will be posted shortly.", ephemeral=True
    )


@event_command.error
async def event_error(
    interaction: discord.Interaction, error: app_commands.AppCommandError
) -> None:
    """Handle permission errors for event command."""
    if isinstance(error, app_commands.CheckFailure):
        await interaction.response.send_message(str(error), ephemeral=True)
    elif isinstance(error, app_commands.MissingPermissions):
        await interaction.response.send_message(
            "You need administrator permissions to create events.", ephemeral=True
        )


def run_bot() -> None:
    """Run the Discord bot."""
    token = settings.DISCORD_BOT_TOKEN
    if not token:
        log.error("bot_token_missing", system="discord", subsystem="bot")
        sys.exit(1)

    bot.run(token, log_handler=None)
