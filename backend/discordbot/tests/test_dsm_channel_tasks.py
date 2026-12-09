from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

from django.test import SimpleTestCase

from discordbot.server_management import channel_tasks
from discordbot.server_management.constants import (
    DEFAULT_STAFF_ALLOW,
    SERVER_MANAGEMENT_BITS,
)
from discordbot.server_management.discord_api import DiscordWriteError, Err, Ok
from discordbot.server_management.internal_schemas import LeaseResponse
from discordbot.server_management.internal_schemas_channels import (
    ChannelEpoch,
    ChannelPlan,
    ChannelPlanMember,
    ChannelPlanRecord,
    ChannelPlanTeam,
    DueCleanup,
    JobUpdate,
    OccupancyEntry,
    RecordUpdate,
    RecordUpdateResponse,
    RoleOverwrite,
    WriteFenceRequest,
)

GUILD = "100000000000000071"
BOT = "100000000000000072"
BOT_ROLE = "100000000000000073"
ADMIN_ROLE = "100000000000000074"
CATEGORY = "100000000000000075"
PREEXISTING = "100000000000000076"
MANAGE_ROLES = 1 << 28
DISCORD_EPOCH_MS = 1420070400000


def snowflake_at(when: datetime, seq: int = 0) -> str:
    ms = int(when.timestamp() * 1000) - DISCORD_EPOCH_MS
    return str((ms << 22) + seq)


def _role(role_id: str, position: int, permissions: int = 0) -> dict[str, Any]:
    return {
        "id": role_id,
        "name": f"role {role_id[-2:]}",
        "permissions": str(permissions),
        "position": position,
        "managed": False,
        "mentionable": False,
    }


def _ow(target: str, allow: int, deny: int = 0) -> dict[str, Any]:
    return {"id": target, "type": 0, "allow": str(allow), "deny": str(deny)}


def _channel(
    channel_id: str,
    name: str,
    *,
    type: int = 2,
    parent_id: str | None = CATEGORY,
    overwrites: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": channel_id,
        "guild_id": GUILD,
        "type": type,
        "name": name,
        "parent_id": parent_id,
        "permission_overwrites": overwrites or [],
    }


class FakeApi:
    def __init__(self) -> None:
        self.bot_permissions = SERVER_MANAGEMENT_BITS | 68672
        self.channels: list[dict[str, Any]] = [
            _channel(CATEGORY, "Tournament Category", type=4, parent_id=None)
        ]
        self.voice: dict[str, str] = {}
        self.errors: dict[str, Err] = {}
        self.calls: list[tuple[Any, ...]] = []
        self.created_at = datetime.now(UTC)
        self.seq = 0

    def get_guild(self, g: str) -> Any:
        return Ok(
            {
                "id": g,
                "owner_id": "1",
                "roles": [
                    _role(GUILD, 0),
                    _role(BOT_ROLE, 10, self.bot_permissions),
                    _role(ADMIN_ROLE, 2),
                ],
            }
        )

    def get_bot_user(self, g: str) -> Any:
        return Ok({"id": BOT})

    def get_member(self, g: str, u: str) -> Any:
        return Ok({"user": {"id": BOT}, "roles": [BOT_ROLE]})

    def list_channels(self, g: str) -> Any:
        return Ok(deepcopy(self.channels))

    def create_channel(self, g: str, **kwargs: Any) -> Any:
        self.calls.append(("create_channel", kwargs))
        if err := self.errors.get("create_channel"):
            return err
        self.seq += 1
        parent = next(c for c in self.channels if c["id"] == kwargs["parent_id"])
        channel = _channel(
            snowflake_at(self.created_at, self.seq),
            kwargs["name"],
            overwrites=deepcopy(parent["permission_overwrites"]),
        )
        self.channels.append(channel)
        return Ok(deepcopy(channel))

    def get_channel(self, c: str) -> Any:
        if err := self.errors.get(f"get_channel:{c}"):
            return err
        found = next((x for x in self.channels if x["id"] == c), None)
        return Ok(deepcopy(found)) if found else Err(DiscordWriteError.not_found, 404)

    def delete_channel(self, c: str, reason: str) -> Any:
        self.calls.append(("delete_channel", c))
        self.channels = [x for x in self.channels if x["id"] != c]
        return Ok(None)

    def put_role_overwrite(
        self, c: str, role_id: str, allow: int, deny: int = 0, *, reason: str
    ) -> Any:
        self.calls.append(("put_role_overwrite", c, role_id, allow))
        return Ok(None)

    def get_voice_state(self, g: str, u: str) -> Any:
        if u in self.voice:
            return Ok({"user_id": u, "channel_id": self.voice[u]})
        return Err(DiscordWriteError.not_in_voice, 404, 10065)

    def clear_server_mute(self, g: str, u: str, reason: str) -> Any:
        self.calls.append(("clear_server_mute", u))
        return Ok(None)

    def names(self, *kinds: str) -> list[Any]:
        return [c for c in self.calls if c[0] in kinds]


class FakeClient:
    fence_allowed = True

    def check_write_fence(self, request: WriteFenceRequest) -> bool:
        return self.fence_allowed

    def acquire_scope_lease(self, kind: str, pk: int) -> LeaseResponse:
        return LeaseResponse(acquired=True, lease_id="test-lease")

    def release_scope_lease(self, kind: str, pk: int, lease_id: str) -> None:
        pass

    def __init__(self, plan: ChannelPlan) -> None:
        self.plan = plan
        self.updates: list[RecordUpdate] = []
        self.jobs: list[JobUpdate] = []
        self.record_failures = 0
        self.occupancy: dict[str, OccupancyEntry | None] = {}
        self.due: list[ChannelPlanRecord] = []
        self.due_members: dict[int, list[ChannelPlanMember]] = {}
        self.due_managed: dict[str, list[str]] = {GUILD: [CATEGORY]}
        self.released: list[str] = []
        self.order: list[str] = []

    def fetch_channel_plan(
        self,
        scope_kind: str,
        scope_id: int,
        category_id: str | None = None,
        *,
        job_id: str | None = None,
    ) -> ChannelPlan:
        return self.plan

    def post_record_updates(
        self, updates: list[RecordUpdate]
    ) -> RecordUpdateResponse | None:
        if self.record_failures:
            self.record_failures -= 1
            self.order.append("record_failed")
            return None
        self.updates.extend(updates)
        self.order.extend(f"record:{u.state}" for u in updates)
        return RecordUpdateResponse(applied=[u.id for u in updates])

    def fetch_due_cleanup(self) -> DueCleanup | None:
        return DueCleanup(
            records=self.due,
            members=self.due_members,
            managed_category_ids=self.due_managed,
            lease_id="lease",
            epochs={
                r.id: ChannelEpoch(
                    org_id=1, management_id=1, guild_id=GUILD, generation=0
                )
                for r in self.due
            },
        )

    def release_cleanup(self, lease_id: str) -> None:
        self.released.append(lease_id)

    def fetch_occupancy(
        self, channel_ids: list[str]
    ) -> dict[str, OccupancyEntry | None] | None:
        return {c: self.occupancy.get(c) for c in channel_ids}

    def post_job(self, job_id: str, update: JobUpdate) -> bool:
        self.jobs.append(update)
        return False


def _team(
    pk: int, name: str, members: list[ChannelPlanMember] | None = None
) -> ChannelPlanTeam:
    return ChannelPlanTeam(team_pk=pk, name=name, size=5, members=members or [])


def _claim(rid: int, team_pk: int | None, name: str, **extra: Any) -> ChannelPlanRecord:
    return ChannelPlanRecord(
        id=rid,
        kind="lobby_voice" if team_pk is None else "team_voice",
        state="creating",
        name=name,
        guild_id=GUILD,
        parent_id=CATEGORY,
        team_pk=team_pk,
        user_limit=0 if team_pk is None else 5,
        claimed_at=datetime.now(UTC) - timedelta(seconds=5),
        **extra,
    )


def _plan(**extra: Any) -> ChannelPlan:
    values: dict[str, Any] = {
        "available": True,
        "guild_id": GUILD,
        "category_id": CATEGORY,
        "scope_name": "Cup",
        "managed_category_ids": [CATEGORY],
        "epoch": ChannelEpoch(org_id=1, management_id=1, guild_id=GUILD, generation=0),
    }
    values.update(extra)
    return ChannelPlan(**values)


class _Base(SimpleTestCase):
    def setUp(self) -> None:
        self.api = FakeApi()
        sleeper = patch.object(channel_tasks.time, "sleep")
        self.sleep = sleeper.start()
        self.addCleanup(sleeper.stop)

    def create(
        self, plan: ChannelPlan, claim_ids: list[int], lobby: bool = False
    ) -> tuple[FakeClient, JobUpdate]:
        client = FakeClient(plan)
        result = channel_tasks.run_create(
            "job",
            "tournament",
            1,
            CATEGORY,
            claim_ids,
            lobby,
            client=client,
            api=self.api,
        )
        return client, result


class CreateTests(_Base):
    def test_create_payload_has_no_permission_overwrites(self) -> None:
        plan = _plan(teams=[_team(1, "Team A")], records=[_claim(11, 1, "Team A")])
        _, result = self.create(plan, [11])
        self.assertEqual(result.state, "done")
        ((_, kwargs),) = self.api.names("create_channel")
        self.assertNotIn("permission_overwrites", kwargs)
        self.assertEqual(kwargs["type"], 2)
        self.assertEqual(kwargs["parent_id"], CATEGORY)
        self.assertEqual(kwargs["user_limit"], 5)
        self.assertTrue(result.release_scope)

    def test_records_after_each_create(self) -> None:
        plan = _plan(
            teams=[_team(1, "Team A"), _team(2, "Team B")],
            records=[_claim(11, 1, "Team A"), _claim(12, 2, "Team B")],
        )
        client = FakeClient(plan)
        original = self.api.create_channel

        def tracked(g: str, **kwargs: Any) -> Any:
            client.order.append("create")
            return original(g, **kwargs)

        self.api.create_channel = tracked  # type: ignore[method-assign]
        channel_tasks.run_create(
            "job",
            "tournament",
            1,
            CATEGORY,
            [11, 12],
            False,
            client=client,
            api=self.api,
        )
        self.assertEqual(
            client.order,
            [
                "record:creating",
                "create",
                "record:active",
                "record:creating",
                "create",
                "record:active",
            ],
        )
        active = [u for u in client.updates if u.state == "active"]
        self.assertEqual([u.id for u in active], [11, 12])
        self.assertTrue(all(u.channel_id for u in active))

    def test_category_full_before_any_post(self) -> None:
        self.api.channels += [
            _channel(str(500000000000000000 + i), f"Room {i}") for i in range(49)
        ]
        plan = _plan(
            teams=[_team(1, "A"), _team(2, "B")],
            records=[_claim(11, 1, "A"), _claim(12, 2, "B")],
        )
        client, result = self.create(plan, [11, 12])
        self.assertEqual(result.state, "failed")
        self.assertEqual(result.error, "category_full")
        self.assertEqual(self.api.names("create_channel"), [])
        self.assertEqual({u.state for u in client.updates}, {"deleted"})

    def test_category_overwrites_exceed_bot_before_any_post(self) -> None:
        self.api.channels[0]["permission_overwrites"] = [_ow("999", 0, MANAGE_ROLES)]
        plan = _plan(teams=[_team(1, "A")], records=[_claim(11, 1, "A")])
        client, result = self.create(plan, [11])
        self.assertEqual(result.error, "category_overwrites_exceed_bot")
        self.assertEqual(self.api.names("create_channel"), [])
        self.assertEqual([u.state for u in client.updates], ["deleted"])

    def test_create_dedupes_and_truncates_names(self) -> None:
        self.api.channels.append(_channel(PREEXISTING, "Team A"))
        long_name = "L" * 120
        plan = _plan(
            teams=[
                _team(1, "Team A"),
                _team(2, "Team A"),
                _team(3, long_name),
                _team(4, "   "),
            ],
            records=[
                _claim(11, 1, "Team A"),
                _claim(12, 2, "Team A"),
                _claim(13, 3, long_name[:100]),
                _claim(14, 4, "   "),
            ],
        )
        client, result = self.create(plan, [11, 12, 13, 14])
        names = [kw["name"] for _, kw in self.api.names("create_channel")]
        self.assertEqual(names[0], "Team A (2)")
        self.assertEqual(names[1], "Team A (3)")
        self.assertEqual(names[2], "L" * 100)
        self.assertEqual(names[3], "Team")
        self.assertTrue(all(len(n) <= 100 for n in names))
        preexisting = next(c for c in self.api.channels if c["id"] == PREEXISTING)
        self.assertEqual(preexisting["name"], "Team A")
        self.assertNotIn(PREEXISTING, {u.channel_id for u in client.updates})
        self.assertEqual(result.report[0]["unclaimed_same_name"], PREEXISTING)

    def test_stale_claim_requires_positive_ownership(self) -> None:
        claimed = datetime.now(UTC) - timedelta(minutes=30)
        newer = snowflake_at(claimed + timedelta(seconds=2))
        self.api.channels.append(_channel(newer, "Team A"))
        stale = _claim(11, 1, "Team A").model_copy(update={"claimed_at": claimed})
        client, result = self.create(
            _plan(teams=[_team(1, "Team A")], records=[stale]), []
        )
        self.assertEqual(self.api.names("create_channel"), [])
        self.assertEqual(
            [(u.state, u.channel_id) for u in client.updates], [("creating", None)]
        )
        self.assertEqual(result.report[0]["outcome"], "ownership_unverified")

    def test_preexisting_same_name_plus_stale_claim_not_bound(self) -> None:
        claimed = datetime.now(UTC) - timedelta(minutes=30)
        older = snowflake_at(claimed - timedelta(days=3))
        self.api.channels.append(_channel(older, "Team A"))
        stale = _claim(11, 1, "Team A").model_copy(update={"claimed_at": claimed})
        client, _ = self.create(_plan(teams=[_team(1, "Team A")], records=[stale]), [])
        self.assertEqual(self.api.names("create_channel"), [])
        self.assertNotIn(older, {u.channel_id for u in client.updates})

    def test_unclaimed_same_name_channel_reported_not_touched(self) -> None:
        self.api.channels.append(_channel(PREEXISTING, "team b"))
        plan = _plan(teams=[_team(2, "Team B")], records=[_claim(12, 2, "Team B")])
        _, result = self.create(plan, [12])
        self.assertEqual(result.report[0]["unclaimed_same_name"], PREEXISTING)
        self.assertEqual(self.api.names("delete_channel", "put_role_overwrite"), [])

    def test_create_again_with_lobby_creates_only_lobby(self) -> None:
        active = ChannelPlanRecord(
            id=11,
            kind="team_voice",
            state="active",
            name="Team A",
            channel_id="300000000000000071",
            guild_id=GUILD,
            parent_id=CATEGORY,
            team_pk=1,
        )
        plan = _plan(
            teams=[_team(1, "Team A")],
            records=[active, _claim(20, None, "Cup Lobby")],
            recorded_channel_ids=["300000000000000071"],
        )
        client, result = self.create(plan, [20], lobby=True)
        ((_, kwargs),) = self.api.names("create_channel")
        self.assertEqual(kwargs["name"], "Cup Lobby")
        self.assertEqual(kwargs["user_limit"], 0)
        self.assertEqual(result.state, "done")
        self.assertEqual(client.updates[-1].id, 20)

    def test_stale_lobby_claim_kept_unresolved_when_lobby_not_requested(self) -> None:
        claimed = datetime.now(UTC) - timedelta(minutes=30)
        lobby = snowflake_at(claimed + timedelta(seconds=2))
        self.api.channels.append(_channel(lobby, "Cup Lobby"))
        stale = _claim(20, None, "Cup Lobby").model_copy(update={"claimed_at": claimed})
        ghost = _claim(21, None, "Gone Lobby").model_copy(
            update={"claimed_at": claimed}
        )
        client, result = self.create(
            _plan(teams=[_team(1, "A")], records=[stale, ghost, _claim(11, 1, "A")]),
            [11],
        )
        by_id = {u.id: u for u in client.updates}
        self.assertEqual((by_id[20].state, by_id[20].channel_id), ("creating", None))
        self.assertEqual(by_id[21].state, "creating")
        self.assertEqual(by_id[21].last_error, {"code": "ownership_unverified"})
        ((_, kwargs),) = self.api.names("create_channel")
        self.assertEqual(kwargs["name"], "A")
        self.assertEqual(result.state, "partial")
        self.assertEqual(result.total, 3)

    def test_record_failure_retried_then_record_failed(self) -> None:
        plan = _plan(teams=[_team(1, "A")], records=[_claim(11, 1, "A")])
        client = FakeClient(plan)
        original = client.post_record_updates
        calls = {"n": 0}

        def flaky(updates: list[RecordUpdate]) -> RecordUpdateResponse | None:
            calls["n"] += 1
            if updates[0].state == "active":
                return None
            return original(updates)

        client.post_record_updates = flaky  # type: ignore[method-assign]
        result = channel_tasks.run_create(
            "job", "tournament", 1, CATEGORY, [11], False, client=client, api=self.api
        )
        self.assertEqual(calls["n"], 1 + channel_tasks.RECORD_ATTEMPTS)
        self.assertEqual(self.sleep.call_count, 2)
        self.assertEqual(result.report[0]["outcome"], "record_failed")
        self.assertEqual(result.state, "failed")

    def test_df_role_overwrite_put_when_category_not_applied(self) -> None:
        plan = _plan(
            teams=[_team(1, "A")],
            records=[_claim(11, 1, "A")],
            role_overwrites=[
                RoleOverwrite(role_id=ADMIN_ROLE, allow=DEFAULT_STAFF_ALLOW)
            ],
        )
        self.create(plan, [11])
        (put,) = self.api.names("put_role_overwrite")
        self.assertEqual(put[2:], (ADMIN_ROLE, DEFAULT_STAFF_ALLOW))

    def test_unavailable_plan_writes_nothing(self) -> None:
        _, result = self.create(ChannelPlan(available=False), [11])
        self.assertEqual(result.error, "plan_unavailable")
        self.assertEqual(self.api.calls, [])


def _active(
    rid: int, channel_id: str, *, team_pk: int | None = 1, **extra: Any
) -> ChannelPlanRecord:
    return ChannelPlanRecord(
        id=rid,
        kind="team_voice" if team_pk else "lobby_voice",
        state=extra.pop("state", "active"),
        name="Team",
        channel_id=channel_id,
        guild_id=GUILD,
        parent_id=CATEGORY,
        team_pk=team_pk,
        **extra,
    )


class RemoveTests(_Base):
    def setUp(self) -> None:
        super().setUp()
        self.now = datetime.now(UTC)
        self.ids = ["300000000000000081", "300000000000000082", "300000000000000083"]
        for cid in self.ids:
            self.api.channels.append(_channel(cid, f"Team {cid[-1]}"))

    def remove(
        self, plan: ChannelPlan, client: FakeClient | None = None, **kw: Any
    ) -> tuple[FakeClient, JobUpdate]:
        client = client or FakeClient(plan)
        result = channel_tasks.run_remove(
            "job", "tournament", 1, client=client, api=self.api, **kw
        )
        return client, result

    def empty(self, client: FakeClient, *ids: str) -> None:
        for cid in ids:
            client.occupancy[cid] = OccupancyEntry(member_count=0, observed_at=self.now)

    def test_remove_occupied_stale_unknown_reschedule(self) -> None:
        plan = _plan(
            records=[
                _active(1, self.ids[0], team_pk=1),
                _active(2, self.ids[1], team_pk=2),
                _active(3, self.ids[2], team_pk=3),
            ]
        )
        client = FakeClient(plan)
        client.occupancy[self.ids[0]] = OccupancyEntry(
            member_count=2, observed_at=self.now
        )
        client.occupancy[self.ids[1]] = OccupancyEntry(
            member_count=0, observed_at=self.now - timedelta(minutes=5)
        )
        _, result = self.remove(plan, client)
        self.assertEqual(self.api.names("delete_channel"), [])
        self.assertEqual({u.state for u in client.updates}, {"pending_delete"})
        self.assertEqual({u.delete_attempts for u in client.updates}, {1})
        for update in client.updates:
            assert update.delete_after is not None
            self.assertGreater(update.delete_after, self.now + timedelta(minutes=14))
        self.assertEqual(
            [u.last_error for u in client.updates],
            [
                {"code": "occupied", "delete_intent": "manual"},
                {"code": "occupancy_unknown", "delete_intent": "manual"},
                {"code": "occupancy_unknown", "delete_intent": "manual"},
            ],
        )
        self.assertTrue(result.release_scope)

    def test_twelve_attempts_abandoned(self) -> None:
        plan = _plan(
            records=[
                _active(1, self.ids[0], delete_attempts=11, state="pending_delete")
            ]
        )
        client = FakeClient(plan)
        client.occupancy[self.ids[0]] = OccupancyEntry(
            member_count=1, observed_at=self.now
        )
        self.remove(plan, client, auto=True)
        (update,) = client.updates
        self.assertEqual(update.state, "abandoned")
        self.assertEqual(update.delete_attempts, 12)
        self.assertEqual(update.last_error, {"code": "occupied"})

    def test_manual_remove_resets_attempts_of_abandoned(self) -> None:
        plan = _plan(
            records=[_active(1, self.ids[0], delete_attempts=12, state="abandoned")]
        )
        client = FakeClient(plan)
        self.empty(client, self.ids[0])
        self.remove(plan, client)
        self.assertEqual(
            self.api.names("delete_channel"), [("delete_channel", self.ids[0])]
        )
        auto_client = FakeClient(plan)
        self.remove(plan, auto_client, auto=True)
        self.assertEqual(auto_client.updates, [])

    def test_non_roster_occupant_blocks_delete(self) -> None:
        plan = _plan(
            teams=[
                _team(
                    1,
                    "Team",
                    [ChannelPlanMember(user_pk=1, discord_id="600000000000000001")],
                )
            ],
            records=[_active(1, self.ids[0])],
        )
        client = FakeClient(plan)
        client.occupancy[self.ids[0]] = OccupancyEntry(
            member_count=1, observed_at=self.now
        )
        self.remove(plan, client)
        self.assertEqual(self.api.names("delete_channel", "clear_server_mute"), [])
        self.assertEqual(client.updates[0].state, "pending_delete")

    def test_remove_clears_server_mute_for_team_members(self) -> None:
        lobby = "300000000000000089"
        self.api.channels.append(_channel(lobby, "Lobby"))
        outside = "300000000000000090"
        self.api.channels.append(_channel(outside, "Elsewhere", parent_id="1"))
        members = [
            ChannelPlanMember(user_pk=1, discord_id="600000000000000001"),
            ChannelPlanMember(user_pk=2, discord_id="600000000000000002"),
            ChannelPlanMember(user_pk=3, discord_id="600000000000000003"),
            ChannelPlanMember(user_pk=4, discord_id=None),
        ]
        self.api.voice = {"600000000000000001": lobby, "600000000000000002": outside}
        plan = _plan(
            teams=[_team(1, "Team", members)], records=[_active(1, self.ids[0])]
        )
        client = FakeClient(plan)
        self.empty(client, self.ids[0])
        self.remove(plan, client)
        self.assertEqual(
            self.api.names("clear_server_mute", "delete_channel"),
            [
                ("clear_server_mute", "600000000000000001"),
                ("delete_channel", self.ids[0]),
            ],
        )
        self.assertEqual(client.updates[0].state, "deleted")

    def test_404_marks_missing(self) -> None:
        gone = "300000000000000099"
        plan = _plan(records=[_active(1, gone)])
        client = FakeClient(plan)
        self.empty(client, gone)
        _, result = self.remove(plan, client)
        self.assertEqual([u.state for u in client.updates], ["missing"])
        self.assertEqual(self.api.names("delete_channel"), [])
        self.assertEqual(result.state, "done")

    def test_only_recorded_channel_ids_deleted(self) -> None:
        plan = _plan(records=[_active(1, self.ids[0])])
        client = FakeClient(plan)
        self.empty(client, *self.ids)
        self.remove(plan, client)
        self.assertEqual(
            self.api.names("delete_channel"), [("delete_channel", self.ids[0])]
        )
        remaining = {c["id"] for c in self.api.channels}
        self.assertTrue({self.ids[1], self.ids[2], CATEGORY} <= remaining)

    def test_lost_bot_counts_attempts(self) -> None:
        plan = _plan(records=[_active(1, self.ids[0])])
        client = FakeClient(plan)
        self.api.errors[f"get_channel:{self.ids[0]}"] = Err(
            DiscordWriteError.missing_access, 403, 50001
        )
        self.remove(plan, client)
        self.assertEqual(
            client.updates[0].last_error,
            {"code": "bot_missing", "delete_intent": "manual"},
        )
        self.assertEqual(client.updates[0].state, "pending_delete")


class CleanupTests(_Base):
    def test_cleanup_deletes_due_ownerless_records(self) -> None:
        cid = "300000000000000091"
        self.api.channels.append(_channel(cid, "Old"))
        client = FakeClient(ChannelPlan(available=False))
        client.due = [_active(5, cid, team_pk=None, state="pending_delete")]
        client.occupancy[cid] = OccupancyEntry(
            member_count=0, observed_at=datetime.now(UTC)
        )
        channel_tasks.run_cleanup(client=client, api=self.api)
        self.assertEqual(self.api.names("delete_channel"), [("delete_channel", cid)])
        self.assertEqual([u.state for u in client.updates], ["deleted"])
        self.assertEqual(client.jobs, [])

    def test_cleanup_marks_unverifiable_stale_claim_abandoned(self) -> None:
        client = FakeClient(ChannelPlan(available=False))
        client.due = [
            _claim(6, 1, "Ghost").model_copy(
                update={"claimed_at": datetime.now(UTC) - timedelta(hours=1)}
            )
        ]
        channel_tasks.run_cleanup(client=client, api=self.api)
        self.assertEqual([u.state for u in client.updates], ["abandoned"])
        self.assertEqual(self.api.names("delete_channel"), [])

    def test_cleanup_leaves_same_name_channel_unowned(self) -> None:
        claimed = datetime.now(UTC) - timedelta(hours=1)
        cid = snowflake_at(claimed + timedelta(seconds=2))
        self.api.channels.append(_channel(cid, "Team A"))
        client = FakeClient(ChannelPlan(available=False))
        client.due = [_claim(7, 1, "Team A").model_copy(update={"claimed_at": claimed})]
        channel_tasks.run_cleanup(client=client, api=self.api)
        self.assertEqual(self.api.names("delete_channel"), [])
        (update,) = client.updates
        self.assertEqual((update.state, update.channel_id), ("abandoned", None))
        self.assertIsNone(update.delete_after)
        self.assertIsNone(update.delete_attempts)

    def test_cleanup_abandons_unverifiable_ownerless_claim(self) -> None:
        claimed = datetime.now(UTC) - timedelta(hours=1)
        cid = snowflake_at(claimed + timedelta(seconds=2))
        self.api.channels.append(_channel(cid, "Team A"))
        client = FakeClient(ChannelPlan(available=False))
        client.due = [
            _claim(8, None, "Team A").model_copy(
                update={"claimed_at": claimed, "state": "pending_delete"}
            )
        ]
        channel_tasks.run_cleanup(client=client, api=self.api)
        self.assertEqual(
            [(u.state, u.channel_id) for u in client.updates],
            [("abandoned", None)],
        )
        self.assertEqual(self.api.names("delete_channel"), [])

    def test_cleanup_clears_server_mute_for_team_members(self) -> None:
        cid = "300000000000000092"
        self.api.channels.append(_channel(cid, "Team"))
        member = ChannelPlanMember(user_pk=1, discord_id="600000000000000001")
        self.api.voice = {"600000000000000001": cid}
        client = FakeClient(ChannelPlan(available=False))
        client.due = [_active(9, cid)]
        client.due_members = {9: [member]}
        client.due_managed = {GUILD: [CATEGORY]}
        client.occupancy[cid] = OccupancyEntry(
            member_count=0, observed_at=datetime.now(UTC)
        )
        channel_tasks.run_cleanup(client=client, api=self.api)
        self.assertEqual(
            self.api.names("clear_server_mute", "delete_channel"),
            [("clear_server_mute", "600000000000000001"), ("delete_channel", cid)],
        )

    def test_cleanup_releases_lease_even_on_error(self) -> None:
        client = FakeClient(ChannelPlan(available=False))
        client.due = [_active(10, "300000000000000093")]

        def boom(channel_ids: list[str]) -> Any:
            raise RuntimeError("boom")

        client.fetch_occupancy = boom  # type: ignore[method-assign]
        with self.assertRaises(RuntimeError):
            channel_tasks.run_cleanup(client=client, api=self.api)
        self.assertEqual(client.released, ["lease"])


class TaskShortCircuitTests(SimpleTestCase):
    def test_tasks_skip_in_test_environment(self) -> None:
        with (
            patch.object(channel_tasks, "run_create") as create,
            patch.object(channel_tasks, "run_remove") as remove,
            patch.object(channel_tasks, "run_cleanup") as cleanup,
        ):
            channel_tasks.create_team_channels(
                "j", "tournament", 1, CATEGORY, [1], False
            )
            channel_tasks.remove_team_channels("j", "tournament", 1)
            channel_tasks.cleanup_due_team_channels()
        create.assert_not_called()
        remove.assert_not_called()
        cleanup.assert_not_called()


class RemovalBoundaryTests(RemoveTests):
    def test_live_scope_or_type_change_never_deletes(self) -> None:
        for field, value in (
            ("guild_id", "999999999999999999"),
            ("parent_id", "999999999999999998"),
            ("type", 0),
        ):
            with self.subTest(field=field):
                self.api.calls.clear()
                channel = next(c for c in self.api.channels if c["id"] == self.ids[0])
                old = channel[field]
                channel[field] = value
                plan = _plan(records=[_active(1, self.ids[0])])
                client = FakeClient(plan)
                self.empty(client, self.ids[0])
                self.remove(plan, client)
                self.assertEqual(self.api.names("delete_channel"), [])
                channel[field] = old

    def test_excluded_channel_never_deleted(self) -> None:
        plan = _plan(
            records=[_active(1, self.ids[0])], excluded_channel_ids=[self.ids[0]]
        )
        client = FakeClient(plan)
        self.empty(client, self.ids[0])
        self.remove(plan, client)
        self.assertEqual(self.api.names("delete_channel"), [])

    def test_private_unapproved_channel_never_deleted(self) -> None:
        self.api.channels[1]["permission_overwrites"] = [_ow(GUILD, 0, 1 << 10)]
        plan = _plan(records=[_active(1, self.ids[0])])
        client = FakeClient(plan)
        self.empty(client, self.ids[0])
        self.remove(plan, client)
        self.assertEqual(self.api.names("delete_channel"), [])

    def test_future_occupancy_timestamp_fails_closed(self) -> None:
        plan = _plan(records=[_active(1, self.ids[0])])
        client = FakeClient(plan)
        client.occupancy[self.ids[0]] = OccupancyEntry(
            member_count=0, observed_at=self.now + timedelta(minutes=5)
        )
        self.remove(plan, client)
        self.assertEqual(self.api.names("delete_channel"), [])

    def test_occupancy_rechecked_immediately_before_delete(self) -> None:
        plan = _plan(records=[_active(1, self.ids[0])])
        client = FakeClient(plan)
        readings = iter([0, 1])

        def changed(ids: list[str]) -> dict[str, OccupancyEntry]:
            return {
                self.ids[0]: OccupancyEntry(
                    member_count=next(readings), observed_at=datetime.now(UTC)
                )
            }

        client.fetch_occupancy = changed
        self.remove(plan, client)
        self.assertEqual(self.api.names("delete_channel"), [])
        self.assertEqual(
            client.updates[-1].last_error,
            {"code": "occupied", "delete_intent": "manual"},
        )

    def test_authority_change_after_live_channel_read_blocks_delete(self) -> None:
        plan = _plan(records=[_active(1, self.ids[0])])
        client = FakeClient(plan)
        self.empty(client, self.ids[0])
        original = self.api.get_channel

        def invalidate(cid: str) -> Any:
            result = original(cid)
            client.fence_allowed = False
            return result

        self.api.get_channel = invalidate
        self.remove(plan, client)
        self.assertEqual(self.api.names("delete_channel"), [])


class CreationBoundaryTests(_Base):
    def test_live_parent_must_still_be_category_in_guild(self) -> None:
        for field, value in (("guild_id", "999999999999999999"), ("type", 2)):
            with self.subTest(field=field):
                self.api.calls.clear()
                self.api.channels[0][field] = value
                plan = _plan(teams=[_team(1, "A")], records=[_claim(11, 1, "A")])
                self.create(plan, [11])
                self.assertEqual(self.api.names("create_channel"), [])
                self.api.channels[0].update(guild_id=GUILD, type=4)


class LeaseTests(_Base):
    def test_role_sync_lease_blocks_channel_writes(self) -> None:
        client = FakeClient(_plan(teams=[_team(1, "A")], records=[_claim(11, 1, "A")]))
        client.acquire_scope_lease = lambda kind, pk: LeaseResponse(acquired=False)  # type: ignore[method-assign]
        result = channel_tasks.run_create(
            "job", "tournament", 1, CATEGORY, [11], False, client=client, api=self.api
        )
        self.assertEqual(result.error, "sync_in_progress")
        self.assertEqual(self.api.calls, [])


class AmbiguousCreationTests(_Base):
    def test_retry_never_recreates_an_attempted_unrecorded_claim(self) -> None:
        record = _claim(11, 1, "A").model_copy(update={"creation_started": True})
        client, result = self.create(
            _plan(teams=[_team(1, "A")], records=[record]), [11]
        )
        self.assertEqual(self.api.names("create_channel"), [])
        self.assertEqual(client.updates[-1].state, "creating")
        self.assertEqual(result.report[0]["outcome"], "ownership_unverified")
