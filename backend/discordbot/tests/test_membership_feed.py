import asyncio
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from asgiref.sync import sync_to_async
from django.test import TransactionTestCase, override_settings

from app.models import CustomUser
from discordbot import membership_limits as limits
from discordbot import membership_schemas as s
from discordbot.bot import KettleBot
from discordbot.internal_client.membership_sync import (
    MembershipSyncClient,
    MembershipTransportError,
)
from discordbot.membership_feed import MembershipFeed
from discordbot.membership_fetch import Absent, AccessProof, MembershipFetchError
from discordbot.tests.test_membership_worker import (
    BOT,
    GUILD,
    USER,
    LocalMembershipTransport,
    check,
)
from org.discord_sync import config
from org.models import Organization, OrgUser


@override_settings(
    INTERNAL_SERVICE_TOKEN="membership-worker-test",
    INTERNAL_SERVICE_ALLOWED_IPS=["127.0.0.1"],
)
class MembershipHintIntegrationTest(TransactionTestCase):
    def setUp(self) -> None:
        owner = CustomUser.objects.create(username="hint-owner")
        member = CustomUser.objects.create(username="hint-member", discordId=USER)
        org = Organization.objects.create(
            name="Hint integration", owner=owner, discord_server_id=GUILD
        )
        self.membership_id: int = OrgUser.objects.create(
            organization=org, user=member
        ).pk
        config.set_enabled(org, enabled=True, expected_generation=0, actor=owner)
        guild = SimpleNamespace(id=int(GUILD), unavailable=False)
        bot = SimpleNamespace(guilds=[guild], http=SimpleNamespace(token="synthetic"))
        self.feed: MembershipFeed = MembershipFeed(
            bot, MembershipSyncClient(LocalMembershipTransport())
        )
        self.guild: SimpleNamespace = guild

    async def apply_hint(self) -> bool:
        await self.feed.on_ready()
        try:
            self.feed.on_member_ban(
                self.guild, SimpleNamespace(id=int(USER), bot=False)
            )
            await self.feed.drain_once()
            return await sync_to_async(
                lambda: OrgUser.objects.nocache().get(pk=self.membership_id).is_active
            )()
        finally:
            await self.feed.close()

    async def test_hint_absent_applied_with_fresh_proof(self) -> None:
        with (
            patch(
                "discordbot.membership_worker.verify_guild_access",
                side_effect=lambda *a, **kw: AccessProof(BOT, GUILD, datetime.now(UTC)),
            ),
            patch("discordbot.membership_worker.fetch_member", return_value=Absent()),
        ):
            self.assertFalse(await self.apply_hint())

    async def test_hint_absent_without_proof_not_applied(self) -> None:
        with (
            patch(
                "discordbot.membership_worker.verify_guild_access", return_value=None
            ),
            patch("discordbot.membership_worker.fetch_member", return_value=Absent()),
        ):
            self.assertTrue(await self.apply_hint())


class MembershipFeedTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.guild: SimpleNamespace = SimpleNamespace(id=int(GUILD), unavailable=False)
        self.bot: SimpleNamespace = SimpleNamespace(
            guilds=[self.guild], http=SimpleNamespace(token="bot")
        )
        self.client: Mock = Mock()
        self.client.claim_source.side_effect = lambda body: s.SourceClaimResponse(
            epoch=uuid4(),
            owner_token="owner",
            lease_expires_at=datetime.now(UTC) + timedelta(seconds=90),
        )
        self.client.heartbeat_source.return_value = s.AcceptedResponse(accepted=True)
        self.client.hint.return_value = s.HintResponse(revision=1, checks=[])
        self.client.claim_checks.return_value = s.ClaimChecksResponse(checks=[])
        self.feed: MembershipFeed = MembershipFeed(self.bot, self.client, queue_max=1)
        self.addAsyncCleanup(self.feed.close)

    async def test_bot_joining_guild_claims_without_reconnect(self) -> None:
        self.bot.guilds = []
        await self.feed.on_ready()
        with override_settings(TEST=False):
            await KettleBot.on_guild_join(
                SimpleNamespace(membership_feed=self.feed), self.guild
            )
        self.assertEqual(self.client.claim_source.call_args.args[0].guild_id, GUILD)

    async def test_ready_claims_and_heartbeats(self) -> None:
        await self.feed.on_ready()
        await self.feed.heartbeat_once()
        self.assertEqual(self.client.claim_source.call_args.args[0].guild_id, GUILD)
        self.assertTrue(self.client.heartbeat_source.call_args.args[0].available)

    async def test_disconnect_sends_invalidation(self) -> None:
        await self.feed.on_ready()
        await self.feed.on_disconnect()
        await self.feed.heartbeat_once()
        self.assertEqual(
            [c.args[0].available for c in self.client.heartbeat_source.call_args_list],
            [False],
        )

    async def test_guild_unavailable_and_remove_invalidate(self) -> None:
        await self.feed.on_ready()
        await self.feed.on_guild_unavailable(self.guild)
        await self.feed.on_guild_available(self.guild)
        await self.feed.on_guild_remove(self.guild)
        self.assertEqual(
            [c.args[0].available for c in self.client.heartbeat_source.call_args_list],
            [False, False],
        )

    async def test_raw_remove_uncached_member_hints(self) -> None:
        await self.feed.on_ready()
        self.feed.on_raw_member_remove(
            SimpleNamespace(
                guild_id=int(GUILD), user=SimpleNamespace(id=int(USER), bot=False)
            )
        )
        await self.feed.drain_once()
        hint = self.client.hint.call_args.args[0]
        self.assertEqual(
            (hint.guild_id, hint.discord_id, hint.kind), (GUILD, USER, "member_changed")
        )
        self.assertTrue(hint.delivery_id)

    async def test_ban_coalesces_with_remove(self) -> None:
        await self.feed.on_ready()
        user = SimpleNamespace(id=int(USER), bot=False)
        self.feed.on_member_ban(self.guild, user)
        self.feed.on_raw_member_remove(SimpleNamespace(guild_id=int(GUILD), user=user))
        await self.feed.drain_once()
        self.assertEqual(self.client.hint.call_count, 1)
        self.assertTrue(self.feed.queue.empty())

    async def test_bot_members_ignored(self) -> None:
        self.feed.on_member_join(
            SimpleNamespace(guild=self.guild, id=int(BOT), bot=True)
        )
        self.feed.on_member_ban(self.guild, SimpleNamespace(id=int(BOT), bot=True))
        self.assertTrue(self.feed.queue.empty())

    async def test_queue_overflow_drops_and_logs(self) -> None:
        with patch("discordbot.membership_feed.log") as log:
            self.feed.on_member_join(
                SimpleNamespace(guild=self.guild, id=int(USER), bot=False)
            )
            self.feed.on_member_join(
                SimpleNamespace(guild=self.guild, id=int(USER) + 1, bot=False)
            )
        self.assertEqual(self.feed.queue.qsize(), 1)
        self.assertEqual(log.warning.call_args.args[0], "membership_feed_hint_dropped")

    def heartbeat_flags(self) -> list[bool]:
        return [
            c.args[0].hints_dropped
            for c in self.client.heartbeat_source.call_args_list
            if c.args[0].available
        ]

    async def test_overflow_flags_next_heartbeat_until_accepted(self) -> None:
        await self.feed.on_ready()
        for offset in range(2):
            self.feed.on_member_join(
                SimpleNamespace(guild=self.guild, id=int(USER) + offset, bot=False)
            )
        self.client.heartbeat_source.side_effect = [
            s.AcceptedResponse(accepted=False),
            *[s.AcceptedResponse(accepted=True)] * 3,
        ]
        for _ in range(4):
            await self.feed.heartbeat_once()
        self.assertEqual(self.heartbeat_flags(), [True, True, False])

    async def test_rejected_hint_flags_next_heartbeat(self) -> None:
        await self.feed.on_ready()
        self.client.hint.side_effect = MembershipTransportError(400, "invalid_request")
        self.feed.on_member_join(
            SimpleNamespace(guild=self.guild, id=int(USER), bot=False)
        )
        await self.feed.drain_once()
        await self.feed.heartbeat_once()
        await self.feed.heartbeat_once()
        self.assertEqual(self.heartbeat_flags(), [True, False])

    async def test_delivered_hint_leaves_heartbeat_clean(self) -> None:
        await self.feed.on_ready()
        self.feed.on_member_join(
            SimpleNamespace(guild=self.guild, id=int(USER), bot=False)
        )
        await self.feed.drain_once()
        await self.feed.heartbeat_once()
        self.assertEqual(self.heartbeat_flags(), [False])

    def test_default_queue_bound_matches_limit(self) -> None:
        feed = MembershipFeed(self.bot, self.client)
        self.assertEqual(feed.queue.maxsize, limits.HINT_QUEUE_MAX)

    async def test_backend_timeout_retries_with_backoff(self) -> None:
        await self.feed.on_ready()
        self.client.hint.side_effect = [
            MembershipTransportError(None, "unavailable"),
            MembershipTransportError(None, "unavailable"),
            s.HintResponse(revision=1, checks=[]),
        ]
        self.feed.on_member_join(
            SimpleNamespace(guild=self.guild, id=int(USER), bot=False)
        )
        with patch(
            "discordbot.membership_feed.asyncio.sleep", new_callable=AsyncMock
        ) as sleep:
            await self.feed.drain_once()
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [1, 2])
        self.assertEqual(
            len({c.args[0].delivery_id for c in self.client.hint.call_args_list}), 1
        )

    async def test_restart_reclaims_new_epoch(self) -> None:
        await self.feed.on_ready()
        previous = self.feed.sources[GUILD]
        await self.feed.on_resumed()
        self.assertNotEqual(previous.epoch, self.feed.sources[GUILD].epoch)
        self.assertEqual(
            self.client.claim_source.call_args.args[0].current_owner_token, "owner"
        )

    async def test_hint_absent_applied_with_fresh_proof(self) -> None:
        await self.feed.on_ready()
        self.client.claim_checks.return_value = s.ClaimChecksResponse(checks=[check()])
        proof = AccessProof(BOT, GUILD, datetime.now(UTC))
        self.feed.on_member_ban(self.guild, SimpleNamespace(id=int(USER), bot=False))
        order: list[str] = []
        self.client.claim_checks.side_effect = lambda body: (
            order.append("claim") or s.ClaimChecksResponse(checks=[check()])
        )
        with (
            patch(
                "discordbot.membership_worker.verify_guild_access",
                side_effect=lambda *a, **kw: (order.append("proof") or proof),
            ),
            patch("discordbot.membership_worker.fetch_member", return_value=Absent()),
        ):
            await self.feed.drain_once()
        self.assertEqual(order, ["claim", "proof"])
        body = self.client.results.call_args.args[0]
        self.assertEqual(body.results[0].state, "absent")
        self.assertEqual(body.access_proof.checked_at, proof.checked_at)

    async def test_hint_access_failure_posts_unavailable(self) -> None:
        await self.feed.on_ready()
        self.client.claim_checks.return_value = s.ClaimChecksResponse(checks=[check()])
        self.feed.on_member_ban(self.guild, SimpleNamespace(id=int(USER), bot=False))
        with (
            patch(
                "discordbot.membership_worker.verify_guild_access",
                side_effect=MembershipFetchError("missing_access"),
            ),
            patch("discordbot.membership_worker.fetch_member") as fetch,
        ):
            await self.feed.drain_once()
        fetch.assert_not_called()
        body = self.client.results.call_args.args[0]
        self.assertIsNone(body.access_proof)
        self.assertEqual(body.results[0].state, "unavailable")

    async def test_inflight_change_is_not_coalesced_away(self) -> None:
        await self.feed.on_ready()
        user = SimpleNamespace(guild=self.guild, id=int(USER), bot=False)
        self.feed.on_member_join(user)
        loop = asyncio.get_running_loop()
        self.client.hint.side_effect = lambda body: (
            loop.call_soon_threadsafe(self.feed.on_member_ban, self.guild, user)
            or s.HintResponse(revision=1, checks=[])
        )
        await self.feed.drain_once()
        self.assertEqual(self.feed.queue.qsize(), 1)

    async def test_close_invalidates_owned_sources(self) -> None:
        await self.feed.on_ready()
        await self.feed.close()
        self.assertFalse(self.client.heartbeat_source.call_args.args[0].available)

    async def test_heartbeat_transient_error_retries_without_new_epoch(self) -> None:
        await self.feed.on_ready()
        epoch = self.feed.sources[GUILD].epoch
        self.client.heartbeat_source.side_effect = [
            MembershipTransportError(None, "unavailable"),
            s.AcceptedResponse(accepted=True),
            s.AcceptedResponse(accepted=True),
        ]
        with patch(
            "discordbot.membership_feed.asyncio.sleep", new_callable=AsyncMock
        ) as sleep:
            await self.feed.heartbeat_once()
        self.assertEqual(self.feed.sources[GUILD].epoch, epoch)
        self.assertEqual(sleep.call_args.args[0], 1)

    async def test_disconnect_during_heartbeat_backoff_preserves_invalidation(
        self,
    ) -> None:
        await self.feed.on_ready()
        self.client.heartbeat_source.side_effect = [
            MembershipTransportError(None, "unavailable"),
            s.AcceptedResponse(accepted=True),
            s.AcceptedResponse(accepted=True),
        ]

        async def disconnect_during_backoff(delay: float) -> None:
            self.feed.connected = False

        with patch(
            "discordbot.membership_feed.asyncio.sleep",
            side_effect=disconnect_during_backoff,
        ):
            await self.feed.heartbeat_once()
        await self.feed.on_disconnect()
        self.assertFalse(self.client.heartbeat_source.call_args.args[0].available)

    async def test_result_timeout_retries_within_claim_window(self) -> None:
        await self.feed.on_ready()
        self.client.claim_checks.return_value = s.ClaimChecksResponse(checks=[check()])
        self.client.results.side_effect = [
            MembershipTransportError(None, "unavailable"),
            s.ApplyCounts(applied=1, unchanged=0, protected=0, stale=0, failed=0),
        ]
        self.feed.on_member_ban(self.guild, SimpleNamespace(id=int(USER), bot=False))
        with (
            patch(
                "discordbot.membership_worker.verify_guild_access",
                side_effect=lambda *a, **kw: AccessProof(BOT, GUILD, datetime.now(UTC)),
            ),
            patch("discordbot.membership_worker.fetch_member", return_value=Absent()),
            patch(
                "discordbot.membership_feed.asyncio.sleep", new_callable=AsyncMock
            ) as sleep,
        ):
            await self.feed.drain_once()
        self.assertEqual(self.client.results.call_count, 2)
        self.assertEqual(sleep.call_args.args[0], 1)

    async def test_no_orm_import(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; import discordbot.membership_feed, discordbot.membership_worker; from django.apps import apps; assert not apps.ready; assert not any(n in ('app.models', 'org.models', 'user.models', 'discordbot.models', 'events.models') for n in sys.modules)",
            ],
            cwd=Path(__file__).resolve().parents[2],
            env={**os.environ},
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
