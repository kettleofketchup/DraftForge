from copy import deepcopy
from typing import Any
from unittest.mock import MagicMock, call, patch

from django.test import SimpleTestCase

from discordbot.server_management import tasks
from discordbot.server_management.constants import (
    DEFAULT_STAFF_ALLOW,
    SERVER_MANAGEMENT_BITS,
)
from discordbot.server_management.discord_api import DiscordWriteError, Err, Ok
from discordbot.server_management.internal_schemas import (
    LeaseResponse,
    OrgList,
    PlanCategory,
    RevocationPlan,
    RevocationResult,
    SyncPlan,
    SyncResult,
    SyncResultResponse,
)

MODULE = "discordbot.server_management.tasks"
GUILD = "100000000000000031"
OTHER_GUILD = "100000000000000032"
BOT = "100000000000000033"
BOT_ROLE = "100000000000000034"
ADMIN_ROLE = "100000000000000040"
STAFF_ROLE = "100000000000000041"
CATEGORY = "100000000000000050"
CHILD = "100000000000000051"
MOVED_OUT = "100000000000000052"
ORPHAN = "100000000000000053"
OUTSIDE = "100000000000000054"
REMOVING = "100000000000000055"
REMOVING_CHILD = "100000000000000056"
U1, U2, U3, U4 = (f"20000000000000000{i}" for i in range(1, 5))


def _role(role_id: str, position: int, permissions: int = 0, **extra: Any) -> dict:
    return {
        "id": role_id,
        "name": f"role {role_id[-2:]}",
        "permissions": str(permissions),
        "position": position,
        "managed": False,
        "mentionable": False,
        **extra,
    }


def _channel(
    channel_id: str,
    *,
    type: int = 2,
    parent_id: str | None = CATEGORY,
    overwrites: list[dict] | None = None,
    guild_id: str = GUILD,
) -> dict:
    return {
        "id": channel_id,
        "guild_id": guild_id,
        "type": type,
        "name": f"channel {channel_id[-2:]}",
        "parent_id": parent_id,
        "permission_overwrites": overwrites or [],
    }


def _ow(target: str, allow: int, deny: int = 0) -> dict:
    return {"id": target, "type": 0, "allow": str(allow), "deny": str(deny)}


def _member(user_id: str, *roles: str) -> dict:
    return {"user": {"id": user_id}, "roles": list(roles)}


class FakeApi:
    def __init__(self, guild_id: str = GUILD) -> None:
        self.guild_id = guild_id
        self.roles = [
            _role(guild_id, 0),
            _role(BOT_ROLE, 10, SERVER_MANAGEMENT_BITS | 68672),
            _role(ADMIN_ROLE, 3),
            _role(STAFF_ROLE, 2),
        ]
        self.channels = [
            _channel(CATEGORY, type=4, parent_id=None),
            _channel(CHILD),
        ]
        self.members = [_member(BOT, BOT_ROLE)]
        self.errors: dict[str, Err] = {}
        self.member_reads: list[list[dict]] = []
        self.member_calls = 0
        self.writes: list[tuple[str, ...]] = []

    def _err(self, key: str) -> Err | None:
        return self.errors.get(key)

    def get_guild(self, g: str) -> Any:
        return self._err("get_guild") or Ok(
            {"id": g, "owner_id": "1", "roles": deepcopy(self.roles)}
        )

    def get_bot_user(self, g: str) -> Any:
        return Ok({"id": BOT})

    def get_member(self, g: str, u: str) -> Any:
        return self._err("get_member") or Ok(_member(BOT, BOT_ROLE))

    def list_channels(self, g: str) -> Any:
        return self._err("list_channels") or Ok(deepcopy(self.channels))

    def list_members(self, g: str) -> Any:
        if err := self._err("list_members"):
            return err
        self.member_calls += 1
        if self.member_calls > 1 and self.member_reads:
            return Ok(self.member_reads.pop(0))
        return Ok(deepcopy(self.members))

    def _write(self, key: str, *args: str) -> Any:
        self.writes.append((key, *args))
        result = (
            self.errors.get(f"{key}:{args[-1]}") or self.errors.get(key) or Ok(None)
        )
        if key == "remove_member_role" and isinstance(result, Ok):
            for member in self.members:
                if member["user"]["id"] == args[-1]:
                    member["roles"] = [r for r in member["roles"] if r != args[1]]
        return result

    def edit_role(self, g: str, r: str, *, reason: str, **fields: Any) -> Any:
        self.writes.append(("edit_role", g, r, str(fields)))
        return Ok({})

    def delete_role(self, g: str, r: str, reason: str) -> Any:
        return self._write("delete_role", g, r)

    def add_member_role(self, g: str, u: str, r: str, reason: str) -> Any:
        return self._write("add_member_role", g, r, u)

    def remove_member_role(self, g: str, u: str, r: str, reason: str) -> Any:
        return self._write("remove_member_role", g, r, u)

    def put_role_overwrite(
        self, c: str, role_id: str, allow: int, deny: int = 0, *, reason: str
    ) -> Any:
        return self._write("put_role_overwrite", role_id, c)

    def delete_role_overwrite(self, c: str, role_id: str, reason: str) -> Any:
        return self._write("delete_role_overwrite", role_id, c)

    def write_keys(self) -> list[str]:
        return [w[0] for w in self.writes]


def _plan(**extra: Any) -> SyncPlan:
    fields: dict[str, Any] = {
        "available": True,
        "generation": 7,
        "state": "enabled",
        "guild_id": GUILD,
        "admin_role_id": ADMIN_ROLE,
        "staff_role_id": STAFF_ROLE,
        "admin_role_origin": "created",
        "staff_role_origin": "adopted",
        "admin_allow": DEFAULT_STAFF_ALLOW,
        "staff_allow": DEFAULT_STAFF_ALLOW,
        "desired_admin": [U1],
        "desired_staff": [U2],
        "categories": [
            PlanCategory(
                channel_id=CATEGORY,
                state="active",
                authorized_mask=SERVER_MANAGEMENT_BITS,
            )
        ],
    }
    fields.update(extra)
    return SyncPlan(**fields)


def _client(plan: SyncPlan | None = None) -> MagicMock:
    client = MagicMock()
    client.acquire_lease.return_value = LeaseResponse(
        acquired=True, lease_id="lease-1", generation=7
    )
    client.acquire_revocation_lease.return_value = LeaseResponse(
        acquired=True, lease_id="lease-r"
    )
    client.fetch_sync_plan.return_value = plan or _plan()
    client.fetch_generation.return_value = 7
    client.post_sync_result.return_value = SyncResultResponse(accepted=True)
    client.post_revocation_result.return_value = True
    return client


class OrgSyncTaskTests(SimpleTestCase):
    def setUp(self) -> None:
        self.api = FakeApi()
        self.api.members += [_member(U1), _member(U2)]
        requeue = patch(f"{MODULE}.sync_org_discord_management.apply_async")
        self.requeue = requeue.start()
        self.addCleanup(requeue.stop)

    def _run(self, client: MagicMock | None = None) -> tuple[SyncResult, MagicMock]:
        client = client or _client()
        tasks.run_org_sync(1, "test", client=client, api=self.api)
        result: SyncResult = client.post_sync_result.call_args.args[1]
        return result, client

    def test_happy_path_writes_roles_and_overwrites(self) -> None:
        result, client = self._run()
        self.assertEqual(result.state, "ok", result.summary)
        self.assertIn(("add_member_role", GUILD, ADMIN_ROLE, U1), self.api.writes)
        self.assertIn(("add_member_role", GUILD, STAFF_ROLE, U2), self.api.writes)
        self.assertEqual(result.summary["overwrites_written"], 4)
        self.assertEqual(result.holders_remaining.admin, 1)
        self.assertEqual(result.categories[0].state, "applied")
        client.release_lease.assert_called_once_with(1, "lease-1")

    def test_failed_adopted_holder_removal_blocks_only_that_roles_grants(
        self,
    ) -> None:
        self.api.members.append(_member(U3, STAFF_ROLE))
        for code in (
            DiscordWriteError.missing_permissions,
            DiscordWriteError.rate_limited,
            DiscordWriteError.http_error,
        ):
            with self.subTest(code=code):
                self.api.writes.clear()
                self.api.errors = {f"remove_member_role:{U3}": Err(code)}
                result, _ = self._run()
                staff_puts = [
                    w
                    for w in self.api.writes
                    if w[0] == "put_role_overwrite" and w[1] == STAFF_ROLE
                ]
                admin_puts = [
                    w
                    for w in self.api.writes
                    if w[0] == "put_role_overwrite" and w[1] == ADMIN_ROLE
                ]
                self.assertEqual(staff_puts, [])
                self.assertTrue(admin_puts)
                self.assertIn(
                    {
                        "code": "holder_removal_failed",
                        "role_id": STAFF_ROLE,
                        "slot": "staff",
                    },
                    result.summary["blockers"],
                )
                self.assertEqual(result.state, "partial")

    def test_fresh_adopted_holder_snapshot_blocks_unwanted_grants(self) -> None:
        self.api.member_reads = [[_member(BOT, BOT_ROLE), _member(U3, STAFF_ROLE)]]
        result, _ = self._run()
        self.assertEqual(result.state, "partial")
        self.assertFalse(
            any(
                w[0] == "put_role_overwrite" and w[1] == STAFF_ROLE
                for w in self.api.writes
            )
        )
        self.assertTrue(
            any(
                w[0] == "put_role_overwrite" and w[1] == ADMIN_ROLE
                for w in self.api.writes
            )
        )

    def test_partial_failure_continues(self) -> None:
        self.api.errors[f"add_member_role:{U1}"] = Err(DiscordWriteError.http_error)
        result, _ = self._run()
        self.assertEqual(result.state, "partial")
        self.assertIn(("add_member_role", GUILD, STAFF_ROLE, U2), self.api.writes)
        self.assertEqual(result.summary["added"], 1)
        self.assertEqual(result.summary["errors"][0]["target"], f"member:{U1}")

    def test_hierarchy_blocks_adds_removals_run(self) -> None:
        self.api.roles[2] = _role(ADMIN_ROLE, 20)
        self.api.members.append(_member(U3, ADMIN_ROLE))
        result, _ = self._run()
        self.assertIn(("remove_member_role", GUILD, ADMIN_ROLE, U3), self.api.writes)
        self.assertNotIn(("add_member_role", GUILD, ADMIN_ROLE, U1), self.api.writes)
        self.assertIn(("add_member_role", GUILD, STAFF_ROLE, U2), self.api.writes)
        self.assertIn(
            {"code": "role_above_bot", "role_id": ADMIN_ROLE, "slot": "admin"},
            result.summary["blockers"],
        )

    def test_plan_unavailable_no_writes(self) -> None:
        client = _client(SyncPlan(available=False))
        self.assertIsNone(tasks.run_org_sync(1, "test", client=client, api=self.api))
        self.assertEqual(self.api.writes, [])
        client.post_sync_result.assert_not_called()
        client.release_lease.assert_called_once()

    def test_members_fetch_error_no_writes(self) -> None:
        self.api.errors["list_members"] = Err(DiscordWriteError.http_error)
        result, _ = self._run()
        self.assertEqual(self.api.writes, [])
        self.assertEqual(result.state, "failed")

    def test_incomplete_member_list_aborts_without_writes(self) -> None:
        self.api.errors["list_members"] = Err(DiscordWriteError.rate_limited)
        result, _ = self._run()
        self.assertEqual(result.state, "failed")
        self.assertEqual(result.summary["reason"], "members_unavailable")
        self.assertIsNone(result.holders_remaining)
        self.assertEqual(self.api.writes, [])

    def test_lease_held_requeues_with_countdown_15(self) -> None:
        client = _client()
        client.acquire_lease.return_value = LeaseResponse(acquired=False)
        tasks.run_org_sync(1, "test", attempt=3, client=client, api=self.api)
        self.requeue.assert_called_once_with(
            args=[1, "test"], kwargs={"attempt": 4}, countdown=15
        )
        client.fetch_sync_plan.assert_not_called()
        self.requeue.reset_mock()
        tasks.run_org_sync(1, "test", attempt=20, client=client, api=self.api)
        self.requeue.assert_not_called()

    def test_generation_advance_stops_and_requeues(self) -> None:
        users = [f"3000000000000000{i:02d}" for i in range(15)]
        self.api.members += [_member(u) for u in users]
        client = _client(_plan(desired_admin=users, desired_staff=[]))
        client.fetch_generation.return_value = 8
        result, _ = self._run(client)
        self.assertEqual(len(self.api.writes), 10)
        self.assertEqual(result.summary["stopped"], "generation_advanced")
        self.assertEqual(result.state, "partial")
        self.requeue.assert_called_once_with(
            args=[1, "test"], kwargs={"attempt": 0}, countdown=5
        )

    def test_server_requeue_flag_requeues(self) -> None:
        client = _client()
        client.post_sync_result.return_value = SyncResultResponse(
            accepted=True, requeue=True
        )
        self._run(client)
        self.requeue.assert_called_once()

    def test_role_deleted_in_discord_no_writes_for_role(self) -> None:
        del self.api.roles[2]
        result, _ = self._run()
        self.assertTrue(result.role_missing.admin)
        self.assertFalse(result.role_missing.staff)
        self.assertFalse(any(ADMIN_ROLE in w for w in self.api.writes))
        self.assertIn(("add_member_role", GUILD, STAFF_ROLE, U2), self.api.writes)

    def test_category_missing_reported(self) -> None:
        self.api.channels = [_channel(CHILD)]
        result, _ = self._run()
        self.assertEqual(
            [(c.channel_id, c.state) for c in result.categories],
            [(CATEGORY, "missing")],
        )
        self.assertNotIn("put_role_overwrite", self.api.write_keys())

    def test_adopted_role_with_outside_overwrite_not_added(self) -> None:
        self.api.channels.append(
            _channel(OUTSIDE, parent_id=None, overwrites=[_ow(STAFF_ROLE, 1024)])
        )
        self.api.errors[f"delete_role_overwrite:{OUTSIDE}"] = Err(
            DiscordWriteError.missing_permissions
        )
        result, _ = self._run()
        self.assertNotIn(("add_member_role", GUILD, STAFF_ROLE, U2), self.api.writes)
        self.assertIn(("add_member_role", GUILD, ADMIN_ROLE, U1), self.api.writes)
        self.assertIn(
            {"code": "role_has_overwrites", "role_id": STAFF_ROLE, "slot": "staff"},
            result.summary["blockers"],
        )
        del self.api.errors[f"delete_role_overwrite:{OUTSIDE}"]
        self.api.writes.clear()
        self._run()
        self.assertIn(("add_member_role", GUILD, STAFF_ROLE, U2), self.api.writes)

    def test_created_role_permissions_reset_to_zero(self) -> None:
        self.api.roles[2] = _role(ADMIN_ROLE, 3, 1024)
        result, _ = self._run()
        self.assertEqual(
            self.api.writes[0], ("edit_role", GUILD, ADMIN_ROLE, "{'permissions': '0'}")
        )
        self.assertIn(("add_member_role", GUILD, ADMIN_ROLE, U1), self.api.writes)
        self.assertEqual(result.state, "ok")

    def test_adopted_role_with_permissions_not_added_or_reset(self) -> None:
        self.api.roles[3] = _role(STAFF_ROLE, 2, 1024)
        result, _ = self._run()
        self.assertNotIn("edit_role", self.api.write_keys())
        self.assertNotIn(("add_member_role", GUILD, STAFF_ROLE, U2), self.api.writes)
        self.assertIn(
            {"code": "role_has_permissions", "role_id": STAFF_ROLE, "slot": "staff"},
            result.summary["blockers"],
        )

    def test_stray_overwrites_removed(self) -> None:
        self.api.channels += [
            _channel(MOVED_OUT, parent_id=None, overwrites=[_ow(ADMIN_ROLE, 1024)]),
            _channel(
                ORPHAN,
                parent_id="100000000000000099",
                overwrites=[_ow(STAFF_ROLE, 1024), _ow("100000000000000098", 1024)],
            ),
        ]
        result, _ = self._run()
        self.assertIn(("delete_role_overwrite", ADMIN_ROLE, MOVED_OUT), self.api.writes)
        self.assertIn(("delete_role_overwrite", STAFF_ROLE, ORPHAN), self.api.writes)
        self.assertEqual(result.summary["stray_overwrites_removed"], 2)
        self.assertEqual(
            sum(1 for w in self.api.writes if w[0] == "delete_role_overwrite"), 2
        )

    def test_removing_category_reported_removed_after_cleanup(self) -> None:
        self.api.channels += [
            _channel(
                REMOVING, type=4, parent_id=None, overwrites=[_ow(ADMIN_ROLE, 1024)]
            ),
            _channel(
                REMOVING_CHILD, parent_id=REMOVING, overwrites=[_ow(STAFF_ROLE, 1024)]
            ),
        ]
        plan = _plan()
        plan.categories.append(
            PlanCategory(channel_id=REMOVING, state="removing", authorized_mask=0)
        )
        self.api.errors[f"delete_role_overwrite:{REMOVING_CHILD}"] = Err(
            DiscordWriteError.http_error
        )
        result, _ = self._run(_client(plan))
        self.assertNotIn(REMOVING, [c.channel_id for c in result.categories])
        del self.api.errors[f"delete_role_overwrite:{REMOVING_CHILD}"]
        result, _ = self._run(_client(plan))
        self.assertIn(
            (REMOVING, "removed"), [(c.channel_id, c.state) for c in result.categories]
        )

    def test_bot_missing_fails_cleanly(self) -> None:
        self.api.errors["list_channels"] = Err(
            DiscordWriteError.bot_missing, 404, 10004
        )
        result, client = self._run()
        self.assertEqual(result.state, "failed")
        self.assertEqual(result.summary["reason"], "bot_missing")
        self.assertEqual(self.api.writes, [])
        client.release_lease.assert_called_once()

    def test_disable_retry_until_zero_holders(self) -> None:
        self.api.members = [
            _member(BOT, BOT_ROLE),
            _member(U1, ADMIN_ROLE),
            _member(U2, STAFF_ROLE),
        ]
        plan = _plan(state="revoking", desired_admin=[], desired_staff=[])
        self.api.errors[f"remove_member_role:{U1}"] = Err(
            DiscordWriteError.rate_limited
        )
        first, _ = self._run(_client(plan))
        self.assertEqual(
            (first.holders_remaining.admin, first.holders_remaining.staff), (1, 0)
        )
        self.assertNotIn("put_role_overwrite", self.api.write_keys())
        self.assertNotIn("add_member_role", self.api.write_keys())
        del self.api.errors[f"remove_member_role:{U1}"]
        self.api.members = [_member(BOT, BOT_ROLE), _member(U1, ADMIN_ROLE)]
        second, _ = self._run(_client(plan))
        self.assertEqual(
            (second.holders_remaining.admin, second.holders_remaining.staff), (0, 0)
        )

    def test_pending_key_cleared_before_plan_fetch(self) -> None:
        client = _client()
        self._run(client)
        names = [c[0] for c in client.method_calls]
        self.assertEqual(
            names[:3], ["clear_pending", "acquire_lease", "fetch_sync_plan"]
        )


class RevocationTaskTests(SimpleTestCase):
    def setUp(self) -> None:
        self.api = FakeApi()
        self.api.channels += [
            _channel(OUTSIDE, parent_id=None, overwrites=[_ow(ADMIN_ROLE, 1024)]),
            _channel(MOVED_OUT, parent_id=None),
        ]
        self.api.members += [_member(U1, ADMIN_ROLE), _member(U2, ADMIN_ROLE)]
        self.api.member_reads = [[_member(BOT, BOT_ROLE), _member(U1), _member(U2)]]
        requeue = patch(f"{MODULE}.revoke_discord_role.apply_async")
        self.requeue = requeue.start()
        self.addCleanup(requeue.stop)

    def _plan(self, **extra: Any) -> RevocationPlan:
        fields: dict[str, Any] = {
            "available": True,
            "revocation_id": 9,
            "org_id": 1,
            "guild_id": GUILD,
            "role_id": ADMIN_ROLE,
            "origin": "created",
            "category_ids": [CATEGORY],
            "delete_role": True,
            "reason": "guild_switch",
        }
        fields.update(extra)
        return RevocationPlan(**fields)

    def _run(self, plan: RevocationPlan | None = None) -> RevocationResult:
        self.api.member_calls = 0
        client = _client()
        client.fetch_revocation_plan.return_value = plan or self._plan()
        tasks.run_revocation(9, client=client, api=self.api)
        client.release_revocation_lease.assert_called_once_with(9, "lease-r")
        return client.post_revocation_result.call_args.args[1]

    def test_revoke_removes_holders_overwrites_and_created_role_only(self) -> None:
        self.api.channels[1]["permission_overwrites"] = [_ow(ADMIN_ROLE, 1024)]
        result = self._run()
        self.assertEqual((result.state, result.holders_remaining), ("done", 0))
        self.assertIn(("remove_member_role", GUILD, ADMIN_ROLE, U1), self.api.writes)
        self.assertIn(("remove_member_role", GUILD, ADMIN_ROLE, U2), self.api.writes)
        self.assertIn(("delete_role_overwrite", ADMIN_ROLE, CHILD), self.api.writes)
        self.assertIn(("delete_role_overwrite", ADMIN_ROLE, OUTSIDE), self.api.writes)
        self.assertNotIn(
            ("delete_role_overwrite", ADMIN_ROLE, MOVED_OUT), self.api.writes
        )
        self.assertIn(("delete_role", GUILD, ADMIN_ROLE), self.api.writes)
        self.api.writes.clear()
        self.api.member_reads = [[_member(BOT, BOT_ROLE)]]
        result = self._run(self._plan(origin="adopted", delete_role=False))
        self.assertEqual(result.state, "done")
        self.assertNotIn("delete_role", self.api.write_keys())

    def test_revoke_not_done_before_fresh_zero_read(self) -> None:
        self.api.member_reads = [[_member(BOT, BOT_ROLE), _member(U3, ADMIN_ROLE)]]
        result = self._run(self._plan(origin="adopted", delete_role=False))
        self.assertEqual((result.state, result.holders_remaining), ("pending", 1))

    def test_revoke_bot_missing_and_blocked(self) -> None:
        self.api.errors["get_member"] = Err(DiscordWriteError.not_in_guild)
        self.assertEqual(self._run().state, "bot_missing")
        del self.api.errors["get_member"]
        self.api.errors["remove_member_role"] = Err(
            DiscordWriteError.missing_permissions
        )
        self.api.errors["delete_role"] = Err(DiscordWriteError.missing_permissions)
        self.api.member_reads = [[_member(U1, ADMIN_ROLE)]]
        result = self._run()
        self.assertEqual((result.state, result.holders_remaining), ("blocked", 1))
        self.assertEqual(result.error["blockers"][0]["code"], "missing_permissions")

    def test_revoke_members_unavailable_stays_pending(self) -> None:
        self.api.errors["list_members"] = Err(DiscordWriteError.rate_limited)
        result = self._run()
        self.assertEqual(result.state, "pending")
        self.assertEqual(result.error, {"code": "members_unavailable"})
        self.assertEqual(self.api.writes, [])

    def test_verify_new_guild_while_revoking_old_still_revokes(self) -> None:
        self.api = FakeApi(OTHER_GUILD)
        self.api.channels = [
            _channel(CATEGORY, type=4, parent_id=None, guild_id=OTHER_GUILD),
            _channel(CHILD, guild_id=OTHER_GUILD, overwrites=[_ow(ADMIN_ROLE, 1)]),
        ]
        self.api.members += [_member(U1, ADMIN_ROLE)]
        self.api.member_reads = [[_member(U1)]]
        result = self._run(self._plan(guild_id=OTHER_GUILD))
        self.assertEqual(result.state, "done")
        self.assertTrue(self.api.writes)
        for write in self.api.writes:
            if write[0] in ("remove_member_role", "delete_role"):
                self.assertEqual(write[1], OTHER_GUILD)

    def test_reset_with_reachable_old_guild_removes_holders(self) -> None:
        result = self._run(self._plan(reason="reset", delete_role=False))
        self.assertEqual(result.state, "done")
        self.assertEqual(
            [w for w in self.api.writes if w[0] == "remove_member_role"],
            [
                ("remove_member_role", GUILD, ADMIN_ROLE, U1),
                ("remove_member_role", GUILD, ADMIN_ROLE, U2),
            ],
        )

    def test_role_already_gone_is_done(self) -> None:
        del self.api.roles[2]
        result = self._run()
        self.assertEqual((result.state, result.holders_remaining), ("done", 0))
        self.assertEqual(self.api.writes, [])

    def test_unavailable_plan_and_held_lease(self) -> None:
        client = _client()
        client.fetch_revocation_plan.return_value = RevocationPlan(available=False)
        self.assertIsNone(tasks.run_revocation(9, client=client, api=self.api))
        client.acquire_revocation_lease.assert_not_called()
        client.fetch_revocation_plan.return_value = self._plan()
        client.acquire_revocation_lease.return_value = LeaseResponse(acquired=False)
        tasks.run_revocation(9, client=client, api=self.api)
        self.requeue.assert_called_once_with(
            args=[9], kwargs={"attempt": 1}, countdown=15
        )
        self.assertEqual(self.api.writes, [])


class SyncAllTaskTests(SimpleTestCase):
    def test_sync_all_staggers_20s(self) -> None:
        with (
            patch(f"{MODULE}._is_test_environment", return_value=False),
            patch(f"{MODULE}.internal_client.fetch_org_ids") as listing,
            patch(f"{MODULE}.sync_org_discord_management.apply_async") as sync,
            patch(f"{MODULE}.revoke_discord_role.apply_async") as revoke,
        ):
            listing.return_value = OrgList(org_ids=[4, 5, 6], revocation_ids=[11])
            tasks.sync_all_discord_management()
        self.assertEqual(
            sync.call_args_list,
            [
                call(args=[4, "beat"], countdown=0),
                call(args=[5, "beat"], countdown=20),
                call(args=[6, "beat"], countdown=40),
            ],
        )
        revoke.assert_called_once_with(args=[11], countdown=60)

    def test_tasks_short_circuit_in_test_environment(self) -> None:
        with (
            patch(f"{MODULE}._is_test_environment", return_value=True),
            patch(f"{MODULE}.run_org_sync") as run_sync,
            patch(f"{MODULE}.run_revocation") as run_revoke,
            patch(f"{MODULE}.internal_client.fetch_org_ids") as listing,
        ):
            tasks.sync_org_discord_management(1, "x")
            tasks.revoke_discord_role(1)
            tasks.sync_all_discord_management()
        run_sync.assert_not_called()
        run_revoke.assert_not_called()
        listing.assert_not_called()
