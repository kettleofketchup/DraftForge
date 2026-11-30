from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

from discordbot.server_management import channel_tasks, reconcile, tasks
from discordbot.server_management.constants import (
    DEFAULT_ADMIN_ALLOW,
    DEFAULT_STAFF_ALLOW,
)
from discordbot.server_management.discord_api import DiscordWriteError, Err, Ok
from discordbot.server_management.internal_schemas import (
    OccupancyEntry,
    PlanCategory,
    RoleOverwrite,
)
from discordbot.tests import test_dsm_channel_tasks as channels
from discordbot.tests import test_dsm_move_task as moves
from discordbot.tests import test_dsm_sync_task as sync
from discordbot.tests import test_dsm_voice_feed as voice
from discordbot.tests.test_voice_bot import _channel, _client, _guild, _member, _state


class MoveBoundaryTests(moves.MoveTaskTests):
    def test_excluded_source_is_not_moved(self) -> None:
        self.client_.plan = self.client_.plan.model_copy(
            update={"excluded_channel_ids": [moves.LOBBY]}
        )
        self.api.voice = {moves.U1: moves.LOBBY}
        self.assertEqual(self.run_move()[1].outcome, "outside_category")
        self.assertEqual(self.api.named("move_member"), [])

    def test_relocated_destinations_are_not_used(self) -> None:
        for target, source, direction in (
            (moves.TEAM_A, moves.LOBBY, "to_teams"),
            (moves.LOBBY, moves.TEAM_A, "to_lobby"),
        ):
            with self.subTest(target=target):
                self.setUp()
                next(c for c in self.api.channels if c["id"] == target)["parent_id"] = (
                    moves.OTHER_CATEGORY
                )
                self.api.voice = {moves.U1: source}
                self.assertEqual(
                    self.run_move(direction)[1].outcome, "outside_category"
                )
                self.assertEqual(self.api.named("move_member"), [])
                self.assertEqual(self.api.named("clear_server_mute"), [])

    def test_excluded_lobby_destination_is_not_used(self) -> None:
        self.client_.plan = self.client_.plan.model_copy(
            update={"excluded_channel_ids": [moves.LOBBY]}
        )
        self.api.voice = {moves.U1: moves.TEAM_A}
        self.assertEqual(self.run_move("to_lobby")[1].outcome, "outside_category")
        self.assertEqual(self.api.named("move_member"), [])
        self.assertEqual(self.api.named("clear_server_mute"), [])

    def test_invalid_destination_type_guild_or_parent_is_not_used(self) -> None:
        for changes in (
            {"type": 0},
            {"guild_id": "900000000000000001"},
            {"parent_id": moves.OTHER_CATEGORY},
        ):
            with self.subTest(changes=changes):
                self.setUp()
                self.client_.plan.managed_category_ids.append(moves.OTHER_CATEGORY)
                self.api.channels[1].update(changes)
                self.api.voice = {moves.U1: moves.LOBBY}
                self.assertEqual(self.run_move()[1].outcome, "outside_category")
                self.assertEqual(self.api.named("move_member"), [])

    def test_relocated_already_in_target_is_not_authorized(self) -> None:
        self.api.channels[1]["parent_id"] = moves.OTHER_CATEGORY
        self.api.voice = {moves.U1: moves.TEAM_A}
        self.assertEqual(self.run_move()[1].outcome, "outside_category")


class ClaimOwnershipTests(channels._Base):
    def test_newer_same_name_channel_is_not_owned(self) -> None:
        now = datetime.now(UTC)
        claim = channels._claim(11, 1, "Team A").model_copy(
            update={"claimed_at": now - timedelta(hours=1)}
        )
        channel = channels._channel(channels.snowflake_at(now), "Team A")
        self.api.channels.append(channel)
        client, result = self.create(
            channels._plan(teams=[channels._team(1, "Team A")], records=[claim]), []
        )
        self.assertEqual(result.report[0]["outcome"], "ownership_unverified")
        self.assertFalse(any(u.channel_id == channel["id"] for u in client.updates))
        self.assertEqual(self.api.names("create_channel", "delete_channel"), [])

    def test_cleanup_does_not_adopt_unproven_channel(self) -> None:
        now = datetime.now(UTC)
        claim = channels._claim(11, 1, "Team A").model_copy(
            update={"claimed_at": now - timedelta(hours=1)}
        )
        channel = channels._channel(channels.snowflake_at(now), "Team A")
        self.api.channels.append(channel)
        client = channels.FakeClient(channels._plan(records=[claim]))
        client.due = [claim]
        channel_tasks.run_cleanup(client=client, api=self.api)
        self.assertEqual(
            client.updates[-1].last_error, {"code": "ownership_unverified"}
        )
        self.assertIsNone(client.updates[-1].channel_id)
        self.assertEqual(self.api.names("delete_channel"), [])


class AdoptedRevocationTests(sync.RevocationTaskTests):
    def test_zero_holders_does_not_hide_overwrite_failure(self) -> None:
        for code, expected in (
            (DiscordWriteError.missing_permissions, "blocked"),
            (DiscordWriteError.rate_limited, "pending"),
        ):
            with self.subTest(code=code):
                self.api.member_reads = [[sync._member(sync.BOT, sync.BOT_ROLE)]]
                self.api.errors["delete_role_overwrite"] = Err(code)
                result = self._run(self._plan(origin="adopted", delete_role=False))
                self.assertEqual(result.state, expected)
                self.assertEqual(result.holders_remaining, 0)
                self.assertIsNotNone(result.error)


class BotOccupancyTests(voice.DsmVoiceFeedTests):
    async def test_bot_join_and_leave_update_deletion_safety(self) -> None:
        channel = _channel(voice.GUILD, [5])
        feed = self.make_feed(
            _client(
                {voice.GUILD: _guild({voice.DF_CHANNEL: channel}, bots=frozenset({5}))}
            )
        )
        feed.mark_connected()
        await feed.refresh_watched(force=True)
        await feed.post_occupancy(voice.GUILD, [voice.DF_CHANNEL])
        self.assertEqual(self.reports()[-1].channels[0].member_ids, ["5"])
        self.occupancy.reset_mock()
        feed.on_voice_state_update(
            _member(5, bot=True), _state(None), _state(voice.DF_CHANNEL)
        )
        await self.drain(feed)
        self.assertEqual(self.reports()[-1].channels[0].member_ids, ["5"])
        channel.voice_states = {}
        feed.on_voice_state_update(
            _member(5, bot=True), _state(voice.DF_CHANNEL), _state(None)
        )
        await self.drain(feed)
        self.assertEqual(self.reports()[-1].channels[0].member_ids, [])
        self.report.assert_not_called()


class DefaultPermissionCreationTests(channels._Base):
    def test_default_admin_overwrites_can_be_inherited(self) -> None:
        self.api.channels[0]["permission_overwrites"] = [
            channels._ow(channels.BOT_ROLE, channels.MANAGE_ROLES),
        ]
        bot = channel_tasks.read_bot(self.api, channels.GUILD)
        self.assertIsInstance(bot, channel_tasks.BotRead)
        self.assertTrue(
            reconcile.bot_can_write(
                bot.bot_ctx, self.api.channels[0], DEFAULT_ADMIN_ALLOW
            ).ok
        )
        self.api.channels[0]["permission_overwrites"].append(
            channels._ow(channels.ADMIN_ROLE, DEFAULT_ADMIN_ALLOW)
        )
        plan = channels._plan(
            teams=[channels._team(1, "Team A")],
            records=[channels._claim(11, 1, "Team A")],
            role_overwrites=[
                RoleOverwrite(role_id=channels.ADMIN_ROLE, allow=DEFAULT_ADMIN_ALLOW)
            ],
        )
        _, result = self.create(plan, [11])
        self.assertEqual(result.state, "done")
        self.assertEqual(len(self.api.names("create_channel")), 1)
        self.assertEqual(
            self.api.channels[-1]["permission_overwrites"],
            self.api.channels[0]["permission_overwrites"],
        )


class ReconciledApi(channels.FakeApi):
    def get_guild(self, g: str) -> Any:
        result = super().get_guild(g)
        result.value["roles"].append(channels._role(sync.STAFF_ROLE, 1))
        return result

    def list_members(self, g: str) -> Any:
        return Ok([{"user": {"id": channels.BOT}, "roles": [channels.BOT_ROLE]}])

    def edit_role(self, g: str, r: str, *, reason: str, **fields: Any) -> Any:
        return Ok({})

    def put_role_overwrite(
        self, c: str, role_id: str, allow: int, deny: int = 0, *, reason: str
    ) -> Any:
        result = super().put_role_overwrite(c, role_id, allow, deny, reason=reason)
        channel = next(x for x in self.channels if x["id"] == c)
        channel["permission_overwrites"] = [
            x for x in channel["permission_overwrites"] if x["id"] != role_id
        ] + [channels._ow(role_id, allow, deny)]
        return result


class ReconcileThenCreateTests(channels._Base):
    def test_default_reconciled_category_creates_team_channels(self) -> None:
        self.api = ReconciledApi()
        for channel in self.api.channels:
            channel["permission_overwrites"] = [
                channels._ow(channels.BOT_ROLE, channels.MANAGE_ROLES),
                channels._ow(channels.PREEXISTING, 0, 1024),
            ]
        plan = sync._plan(
            guild_id=channels.GUILD,
            admin_role_id=channels.ADMIN_ROLE,
            staff_role_id=sync.STAFF_ROLE,
            admin_allow=DEFAULT_ADMIN_ALLOW,
            desired_admin=[],
            desired_staff=[],
            categories=[
                PlanCategory(
                    channel_id=channels.CATEGORY,
                    state="active",
                    authorized_mask=channels.SERVER_MANAGEMENT_BITS,
                )
            ],
        )
        client = sync._client(plan)
        with patch.object(tasks.sync_org_discord_management, "apply_async"):
            result = tasks.run_org_sync(1, "test", client=client, api=self.api)
        self.assertEqual(result.state, "ok", result.summary)
        self.assertIn(
            channels._ow(channels.ADMIN_ROLE, DEFAULT_ADMIN_ALLOW),
            self.api.channels[0]["permission_overwrites"],
        )
        inherited = deepcopy(self.api.channels[0]["permission_overwrites"])
        channel_plan = channels._plan(
            teams=[channels._team(1, "Team A")],
            records=[channels._claim(11, 1, "Team A")],
            role_overwrites=[
                RoleOverwrite(role_id=channels.ADMIN_ROLE, allow=DEFAULT_ADMIN_ALLOW),
                RoleOverwrite(role_id=sync.STAFF_ROLE, allow=DEFAULT_STAFF_ALLOW),
            ],
        )
        _, created = self.create(channel_plan, [11])
        self.assertEqual(created.state, "done", created.report)
        self.assertEqual(self.api.channels[-1]["permission_overwrites"], inherited)


class CleanupBoundaryTests(channels.RemoveTests):
    def test_excluded_source_not_unmuted_on_cleanup(self) -> None:
        member = channels.ChannelPlanMember(user_pk=1, discord_id="600000000000000001")
        plan = channels._plan(
            teams=[channels._team(1, "A", [member])],
            records=[channels._active(1, self.ids[0], team_pk=1)],
            excluded_channel_ids=[self.ids[1]],
        )
        self.api.voice[member.discord_id] = self.ids[1]
        client = channels.FakeClient(plan)
        self.empty(client, self.ids[0])
        self.remove(plan, client)
        self.assertEqual(self.api.names("clear_server_mute"), [])
        self.assertEqual(
            self.api.names("delete_channel"), [("delete_channel", self.ids[0])]
        )

    def test_bot_only_snapshot_blocks_cleanup(self) -> None:
        cid = self.ids[0]
        plan = channels._plan(records=[channels._active(1, cid, team_pk=1)])
        client = channels.FakeClient(plan)
        client.occupancy[cid] = OccupancyEntry(member_count=1, observed_at=self.now)
        self.remove(plan, client)
        self.assertEqual(self.api.names("delete_channel"), [])
        self.assertEqual(client.updates[-1].last_error, {"code": "occupied"})
