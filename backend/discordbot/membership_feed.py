"""Gateway source leases and coalesced membership hints, using HTTP only."""

import asyncio
from collections.abc import Callable
from typing import Any, TypeVar
from uuid import uuid4

from discordbot import membership_limits as limits
from discordbot import membership_schemas as s
from discordbot.internal_client.membership_sync import (
    MembershipSyncClient,
    MembershipTransportError,
)
from discordbot.membership_worker import process_checks
from telemetry.logging import get_logger

log = get_logger(__name__)
Result = TypeVar("Result")


class MembershipFeed:
    def __init__(
        self,
        bot: Any,
        client: MembershipSyncClient,
        *,
        queue_max: int = limits.HINT_QUEUE_MAX,
    ) -> None:
        self.bot: Any = bot
        self.client: MembershipSyncClient = client
        self.sources: dict[str, s.SourceClaimResponse] = {}
        self.queue: asyncio.Queue[tuple[str, str, str]] = asyncio.Queue(
            maxsize=queue_max
        )
        self.pending: set[tuple[str, str]] = set()
        self.dropped: dict[str, int] = {}
        self.connected: bool = False
        self.available: set[str] = set()
        self.producer_id: str = f"gateway-{uuid4()}"
        self._lock: asyncio.Lock = asyncio.Lock()
        self._tasks: list[asyncio.Task[None]] = []

    def start(self) -> None:
        if not self._tasks:
            self._tasks = [
                asyncio.create_task(self.worker()),
                asyncio.create_task(self.heartbeat_loop()),
            ]

    async def _retry(self, call: Callable[[], Result], guild_id: str) -> Result | None:
        delay = 1
        while self.connected and guild_id in self.available:
            try:
                return await asyncio.to_thread(call)
            except MembershipTransportError as exc:
                log.warning(
                    "membership_feed_retry",
                    system="discord",
                    subsystem="members",
                    guild_id=guild_id,
                    reason=exc.code,
                    retry_after=delay,
                )
                if exc.status is not None and 400 <= exc.status < 500:
                    return None
                await asyncio.sleep(delay)
                delay = min(60, delay * 2)
        return None

    async def _claim(self, guild_id: str) -> None:
        async with self._lock:
            previous = self.sources.get(guild_id)
            body = s.SourceClaimRequest(
                guild_id=guild_id,
                producer_id=self.producer_id,
                current_owner_token=previous.owner_token if previous else None,
            )
            source = await self._retry(lambda: self.client.claim_source(body), guild_id)
            if source is not None:
                self.sources[guild_id] = source

    async def on_ready(self) -> None:
        self.connected = True
        self.available = {str(g.id) for g in self.bot.guilds if not g.unavailable}
        for guild_id in sorted(self.available):
            await self._claim(guild_id)

    async def on_resumed(self) -> None:
        await self.on_ready()

    async def on_guild_available(self, guild: Any) -> None:
        guild_id = str(guild.id)
        self.available.add(guild_id)
        if self.connected:
            await self._claim(guild_id)

    async def _invalidate(self, guild_id: str) -> None:
        async with self._lock:
            source = self.sources.get(guild_id)
            if source is None:
                return
            try:
                await asyncio.to_thread(
                    self.client.heartbeat_source,
                    s.SourceHeartbeatRequest(
                        guild_id=guild_id,
                        epoch=source.epoch,
                        owner_token=source.owner_token,
                        available=False,
                    ),
                )
            except MembershipTransportError as exc:
                log.warning(
                    "membership_feed_invalidation_failed",
                    system="discord",
                    subsystem="members",
                    guild_id=guild_id,
                    reason=exc.code,
                )

    async def on_disconnect(self) -> None:
        self.connected = False
        for guild_id in list(self.sources):
            await self._invalidate(guild_id)

    async def on_guild_unavailable(self, guild: Any) -> None:
        guild_id = str(guild.id)
        self.available.discard(guild_id)
        await self._invalidate(guild_id)

    async def on_guild_remove(self, guild: Any) -> None:
        await self.on_guild_unavailable(guild)

    async def heartbeat_once(self) -> None:
        if not self.connected:
            return
        for guild_id in sorted(self.available):
            if guild_id not in self.sources:
                await self._claim(guild_id)
                continue
            async with self._lock:
                if not self.connected or guild_id not in self.available:
                    continue
                source = self.sources[guild_id]
                dropped = self.dropped.get(guild_id, 0)
                body = s.SourceHeartbeatRequest(
                    guild_id=guild_id,
                    epoch=source.epoch,
                    owner_token=source.owner_token,
                    available=True,
                    hints_dropped=dropped > 0,
                )
                result = await self._retry(
                    lambda: self.client.heartbeat_source(body), guild_id
                )
                if dropped and result is not None and result.accepted:
                    remaining = self.dropped.get(guild_id, 0) - dropped
                    if remaining > 0:
                        self.dropped[guild_id] = remaining
                    else:
                        self.dropped.pop(guild_id, None)
                if (
                    (result is None or not result.accepted)
                    and self.connected
                    and guild_id in self.available
                ):
                    self.sources.pop(guild_id, None)

    async def heartbeat_loop(self) -> None:
        while True:
            await asyncio.sleep(limits.HEARTBEAT_S)
            await self.heartbeat_once()

    def _drop(self, guild_id: str, discord_id: str, reason: str) -> None:
        self.dropped[guild_id] = self.dropped.get(guild_id, 0) + 1
        log.warning(
            "membership_feed_hint_dropped",
            system="discord",
            subsystem="members",
            guild_id=guild_id,
            discord_id=discord_id,
            reason=reason,
        )

    def _enqueue(self, guild_id: str, user: Any) -> None:
        if user.bot:
            return
        key = (guild_id, str(user.id))
        if key in self.pending:
            return
        try:
            self.queue.put_nowait((*key, str(uuid4())))
        except asyncio.QueueFull:
            self._drop(guild_id, key[1], "overflow")
            return
        self.pending.add(key)

    def on_member_join(self, member: Any) -> None:
        self._enqueue(str(member.guild.id), member)

    def on_raw_member_remove(self, payload: Any) -> None:
        self._enqueue(str(payload.guild_id), payload.user)

    def on_member_ban(self, guild: Any, user: Any) -> None:
        self._enqueue(str(guild.id), user)

    async def drain_once(self) -> None:
        guild_id, discord_id, delivery_id = await self.queue.get()
        self.pending.discard((guild_id, discord_id))
        try:
            source = self.sources.get(guild_id)
            if source is None:
                return
            hint = s.HintRequest(
                guild_id=guild_id,
                epoch=source.epoch,
                owner_token=source.owner_token,
                discord_id=discord_id,
                kind="member_changed",
                delivery_id=delivery_id,
            )
            accepted = await self._retry(lambda: self.client.hint(hint), guild_id)
            if not self.connected or guild_id not in self.available:
                return
            if accepted is None:
                self._drop(guild_id, discord_id, "rejected")
                return
            checks = await self._retry(
                lambda: self.client.claim_checks(s.ClaimChecksRequest(scope="pending")),
                guild_id,
            )
            if checks is not None:
                await self._retry(
                    lambda: process_checks(
                        self.client, checks.checks, token=self.bot.http.token
                    ),
                    guild_id,
                )
        finally:
            self.queue.task_done()

    async def worker(self) -> None:
        while True:
            try:
                await self.drain_once()
            except Exception as exc:
                log.warning(
                    "membership_feed_failed",
                    system="discord",
                    subsystem="members",
                    error_class=type(exc).__name__,
                )

    async def close(self) -> None:
        self.connected = False
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        await self.on_disconnect()
