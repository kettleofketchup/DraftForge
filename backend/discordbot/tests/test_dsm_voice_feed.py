from typing import Any
from unittest.mock import MagicMock, patch

from discordbot.server_management.internal_schemas_channels import OccupancyReport
from discordbot.tests.test_voice_bot import (
    GUILD,
    UNAVAILABLE,
    VoiceFeedTestBase,
    _channel,
    _client,
    _guild,
    _member,
    _state,
)
from discordbot.voice_feed import VoiceFeed

DF_CHANNEL = 700
OTHER_DF = 701


def _watched_with_dsm(*channels: int) -> dict[str, Any]:
    return {
        "available": True,
        "ttl_seconds": 60,
        "channels": [],
        "dsm_channels": [
            {"guild_id": str(GUILD), "channel_id": str(c)} for c in channels
        ],
    }


class DsmVoiceFeedTests(VoiceFeedTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.get_watched.return_value = _watched_with_dsm(DF_CHANNEL)
        self.occupancy = MagicMock(return_value=True)
        patcher = patch("discordbot.voice_feed.post_occupancy", self.occupancy)
        patcher.start()
        self.addCleanup(patcher.stop)

    def reports(self) -> list[OccupancyReport]:
        return [c.args[0] for c in self.occupancy.call_args_list]

    async def connected(self, channels: dict[int, MagicMock]) -> VoiceFeed:
        feed = self.make_feed(_client({GUILD: _guild(channels)}))
        feed.mark_connected()
        await feed.refresh_watched(force=True)
        return feed

    async def test_df_channel_ids_watched_without_presence_rows(self) -> None:
        feed = await self.connected({})
        self.assertEqual(feed.dsm_watched, {DF_CHANNEL: GUILD})
        self.assertEqual(feed.watched, {})
        feed.on_voice_state_update(_member(5), _state(None), _state(DF_CHANNEL))
        await self.drain(feed)
        self.report.assert_not_called()

    async def test_join_and_leave_post_snapshot_with_member_ids(self) -> None:
        ch = _channel(GUILD, [5])
        feed = await self.connected({DF_CHANNEL: ch})
        feed.on_voice_state_update(_member(5), _state(None), _state(DF_CHANNEL))
        await self.drain(feed)
        ch.voice_states = {}
        feed.on_voice_state_update(_member(5), _state(DF_CHANNEL), _state(None))
        await self.drain(feed)
        first, second = self.reports()
        self.assertEqual(first.guild_id, str(GUILD))
        self.assertEqual(
            [(c.channel_id, c.member_ids) for c in first.channels],
            [(str(DF_CHANNEL), ["5"])],
        )
        self.assertEqual(second.channels[0].member_ids, [])

    async def test_occupied_channel_never_posts_empty_list(self) -> None:
        ch = _channel(GUILD, [5, 6])
        feed = await self.connected({DF_CHANNEL: ch})
        ch.voice_states = {6: MagicMock()}
        feed.on_voice_state_update(_member(5), _state(DF_CHANNEL), _state(None))
        await self.drain(feed)
        (report,) = self.reports()
        self.assertEqual(report.channels[0].member_ids, ["6"])

    async def test_unknown_channel_posts_nothing(self) -> None:
        feed = await self.connected({})
        feed.on_voice_state_update(_member(5), _state(DF_CHANNEL), _state(None))
        await self.drain(feed)
        self.occupancy.assert_not_called()

    async def test_snapshot_posts_all_df_channels(self) -> None:
        self.get_watched.return_value = _watched_with_dsm(DF_CHANNEL, OTHER_DF)
        feed = await self.connected(
            {DF_CHANNEL: _channel(GUILD, [5]), OTHER_DF: _channel(GUILD, [])}
        )
        self.clock.now += 61
        await feed.post_snapshots()
        (report,) = self.reports()
        self.assertEqual(
            [(c.channel_id, c.member_ids) for c in report.channels],
            [(str(DF_CHANNEL), ["5"]), (str(OTHER_DF), [])],
        )

    async def test_refresh_keeps_df_ids_when_backend_unavailable(self) -> None:
        feed = await self.connected({})
        self.get_watched.return_value = UNAVAILABLE
        await feed.refresh_watched(force=True)
        self.assertEqual(feed.dsm_watched, {DF_CHANNEL: GUILD})

    async def test_malformed_watched_payload_keeps_previous_set(self) -> None:
        feed = await self.connected({})
        self.get_watched.return_value = {
            "available": True,
            "channels": [],
            "dsm_channels": [{"channel_id": "not-a-number", "guild_id": str(GUILD)}],
        }
        await feed.refresh_watched(force=True)
        self.assertEqual(feed.dsm_watched, {DF_CHANNEL: GUILD})
        self.get_watched.return_value = {
            "available": True,
            "channels": [],
            "dsm_channels": [{"guild_id": str(GUILD)}],
        }
        await feed.refresh_watched(force=True)
        self.assertEqual(feed.dsm_watched, {DF_CHANNEL: GUILD})

    async def test_bot_occupant_is_counted_even_when_presence_ignores_bots(
        self,
    ) -> None:
        ch = _channel(GUILD, [5])
        feed = await self.connected({DF_CHANNEL: ch})
        feed.client.get_guild(GUILD).get_member.return_value = _member(5, bot=True)
        feed.on_voice_state_update(
            _member(5, bot=True), _state(None), _state(DF_CHANNEL)
        )
        await self.drain(feed)
        self.assertEqual(self.reports()[0].channels[0].member_ids, ["5"])
        self.report.assert_not_called()

    async def test_disconnected_direct_occupancy_report_is_refused(self) -> None:
        feed = await self.connected({DF_CHANNEL: _channel(GUILD, [])})
        feed.mark_disconnected()
        await feed.post_occupancy(GUILD, [DF_CHANNEL])
        self.occupancy.assert_not_called()

    async def test_disconnect_invalidates_the_last_empty_report(self) -> None:
        feed = await self.connected({DF_CHANNEL: _channel(GUILD, [])})
        feed.mark_disconnected()
        await self.drain(feed)
        (report,) = self.reports()
        self.assertFalse(report.available)
        self.assertEqual([c.channel_id for c in report.channels], [str(DF_CHANNEL)])
