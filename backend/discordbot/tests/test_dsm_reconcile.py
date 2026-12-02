from typing import Any

from django.test import SimpleTestCase

from discordbot.permissions.flags import BIT, PermissionFlag
from discordbot.permissions.schemas import RoleSnap
from discordbot.server_management.constants import (
    DEFAULT_ADMIN_ALLOW,
    DEFAULT_STAFF_ALLOW,
)
from discordbot.server_management.reconcile import (
    BotCtx,
    CategoryPlan,
    OverwriteWrite,
    bot_can_write,
    hierarchy_ok,
    managed_target_ids,
    outside_overwrites,
    plan_overwrites,
    plan_role_sync,
    plan_stray_overwrites,
)

GUILD = "100000000000000001"
BOT = "100000000000000002"
BOT_ROLE = "100000000000000003"
ADMIN_ROLE = "100000000000000010"
STAFF_ROLE = "100000000000000011"
OTHER_ROLE = "100000000000000012"
CATEGORY = "100000000000000020"
LOBBY = "100000000000000021"
TEAM_1 = "100000000000000022"
PRIVATE = "100000000000000023"
OUTSIDE = "100000000000000024"
OTHER_CATEGORY = "100000000000000025"

U1 = "200000000000000001"
U2 = "200000000000000002"
U3 = "200000000000000003"
U4 = "200000000000000004"


def bits(*names: str) -> int:
    result = 0
    for name in names:
        result |= BIT[PermissionFlag(name)]
    return result


MR = bits("MANAGE_ROLES")
CONNECT = bits("CONNECT")
BOT_GUILD_BITS = DEFAULT_ADMIN_ALLOW | bits("SEND_MESSAGES")


def bot_ctx(
    guild_bits: int = BOT_GUILD_BITS, *, is_admin: bool = False, is_owner: bool = False
) -> BotCtx:
    roles = [
        RoleSnap(GUILD, 0, False, False),
        RoleSnap(BOT_ROLE, guild_bits, False, True),
    ]
    return BotCtx(
        bot_id=BOT,
        is_owner=is_owner,
        is_admin=is_admin,
        top_position=5,
        top_role_id=BOT_ROLE,
        guild_bits=guild_bits,
        roles=roles,
        member_role_ids=[BOT_ROLE],
    )


def ow(target: str, allow: int = 0, deny: int = 0, kind: int = 0) -> dict[str, Any]:
    return {"id": target, "type": kind, "allow": str(allow), "deny": str(deny)}


def channel(
    cid: str,
    type_: int = 2,
    parent: str | None = CATEGORY,
    overwrites: list[dict[str, Any]] | None = None,
    name: str = "Team 1 Voice",
) -> dict[str, Any]:
    return {
        "id": cid,
        "guild_id": GUILD,
        "type": type_,
        "name": name,
        "parent_id": parent,
        "permission_overwrites": overwrites or [],
    }


def category(overwrites: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return channel(CATEGORY, 4, None, overwrites, "Tournament Category")


def plan(
    mask: int = DEFAULT_ADMIN_ALLOW,
    excluded: frozenset[str] = frozenset(),
    state: str = "active",
    cid: str = CATEGORY,
) -> CategoryPlan:
    return CategoryPlan(
        channel_id=cid,
        state=state,  # type: ignore[arg-type]
        authorized_mask=mask,
        excluded_channel_ids=excluded,
        lobby_channel_id=LOBBY,
    )


def member(uid: str, *roles: str) -> dict[str, Any]:
    return {"user": {"id": uid}, "roles": list(roles)}


ROLE_BITS = {ADMIN_ROLE: DEFAULT_ADMIN_ALLOW, STAFF_ROLE: DEFAULT_STAFF_ALLOW}


class PlanRoleSyncTests(SimpleTestCase):
    def test_role_diff_add_remove(self) -> None:
        diff = plan_role_sync(
            {U1},
            {U2},
            [member(U1), member(U2, STAFF_ROLE), member(U3, ADMIN_ROLE, STAFF_ROLE)],
            ADMIN_ROLE,
            STAFF_ROLE,
            can_add_admin=True,
            can_add_staff=True,
        )
        self.assertEqual(diff.add, [(U1, ADMIN_ROLE)])
        self.assertEqual(sorted(diff.remove), [(U3, ADMIN_ROLE), (U3, STAFF_ROLE)])
        self.assertEqual(diff.skipped_not_in_guild, set())

    def test_owner_in_both_sets_gets_admin_only(self) -> None:
        diff = plan_role_sync(
            {U1},
            {U1},
            [member(U1, STAFF_ROLE)],
            ADMIN_ROLE,
            STAFF_ROLE,
            can_add_admin=True,
            can_add_staff=True,
        )
        self.assertEqual(diff.add, [(U1, ADMIN_ROLE)])
        self.assertEqual(diff.remove, [(U1, STAFF_ROLE)])

    def test_not_in_guild_skipped(self) -> None:
        diff = plan_role_sync(
            {U1, U4},
            {U2},
            [member(U1, ADMIN_ROLE)],
            ADMIN_ROLE,
            STAFF_ROLE,
            can_add_admin=True,
            can_add_staff=True,
        )
        self.assertEqual(diff.add, [])
        self.assertEqual(diff.remove, [])
        self.assertEqual(diff.skipped_not_in_guild, {U2, U4})

    def test_can_add_false_still_removes(self) -> None:
        diff = plan_role_sync(
            {U1},
            {U2},
            [member(U1), member(U2), member(U3, ADMIN_ROLE), member(U4, STAFF_ROLE)],
            ADMIN_ROLE,
            STAFF_ROLE,
            can_add_admin=False,
            can_add_staff=False,
        )
        self.assertEqual(diff.add, [])
        self.assertEqual(sorted(diff.remove), [(U3, ADMIN_ROLE), (U4, STAFF_ROLE)])

    def test_unset_role_plans_nothing_for_it(self) -> None:
        diff = plan_role_sync(
            {U1},
            {U2},
            [member(U1), member(U2)],
            ADMIN_ROLE,
            None,
            can_add_admin=True,
            can_add_staff=True,
        )
        self.assertEqual(diff.add, [(U1, ADMIN_ROLE)])
        self.assertEqual(diff.remove, [])


class PlanOverwritesTests(SimpleTestCase):
    def channels(
        self, *extra: dict[str, Any], cat_overwrites: list[dict[str, Any]] | None = None
    ) -> dict[str, dict[str, Any]]:
        listed = [category(cat_overwrites), channel(TEAM_1), *extra]
        return {c["id"]: c for c in listed}

    def test_overwrite_plan_only_df_role_ids(self) -> None:
        writes, _ = plan_overwrites(
            bot_ctx(is_admin=True),
            [plan()],
            self.channels(cat_overwrites=[ow(OTHER_ROLE, bits("VIEW_CHANNEL"))]),
            ROLE_BITS,
        )
        self.assertEqual({w.role_id for w in writes}, {ADMIN_ROLE, STAFF_ROLE})
        self.assertTrue(all(w.deny == 0 for w in writes))

    def test_children_by_parent_id(self) -> None:
        writes, _ = plan_overwrites(
            bot_ctx(is_admin=True),
            [plan()],
            self.channels(channel(OUTSIDE, parent=OTHER_CATEGORY)),
            {ADMIN_ROLE: DEFAULT_ADMIN_ALLOW},
        )
        self.assertEqual({w.channel_id for w in writes}, {CATEGORY, TEAM_1})

    def test_noop_when_equal(self) -> None:
        existing = [ow(ADMIN_ROLE, DEFAULT_ADMIN_ALLOW)]
        channels = {
            CATEGORY: category(existing),
            TEAM_1: channel(TEAM_1, overwrites=existing),
        }
        writes, _ = plan_overwrites(
            bot_ctx(is_admin=True),
            [plan()],
            channels,
            {ADMIN_ROLE: DEFAULT_ADMIN_ALLOW},
        )
        self.assertEqual(writes, [])

    def test_equal_allow_nonzero_deny_emits_put(self) -> None:
        channels = {CATEGORY: category([ow(STAFF_ROLE, DEFAULT_STAFF_ALLOW, CONNECT)])}
        writes, _ = plan_overwrites(
            bot_ctx(is_admin=True),
            [plan()],
            channels,
            {STAFF_ROLE: DEFAULT_STAFF_ALLOW},
        )
        self.assertEqual(
            writes, [OverwriteWrite(CATEGORY, STAFF_ROLE, DEFAULT_STAFF_ALLOW, 0)]
        )

    def test_second_run_zero_puts_when_manage_roles_stripped(self) -> None:
        ctx = bot_ctx()
        channels = self.channels()
        writes, issues = plan_overwrites(
            ctx, [plan()], channels, {ADMIN_ROLE: DEFAULT_ADMIN_ALLOW}
        )
        self.assertEqual(len(writes), 2)
        self.assertTrue(all(not w.allow & MR for w in writes))
        self.assertIn(
            "manage_permissions_requires_overwrite", {i["code"] for i in issues}
        )
        for write in writes:
            channels[write.channel_id]["permission_overwrites"].append(
                ow(write.role_id, write.allow, write.deny)
            )
        again, _ = plan_overwrites(
            ctx, [plan()], channels, {ADMIN_ROLE: DEFAULT_ADMIN_ALLOW}
        )
        self.assertEqual(again, [])

    def test_authorized_mask_caps_allow(self) -> None:
        mask = DEFAULT_ADMIN_ALLOW & ~bits("MOVE_MEMBERS")
        writes, issues = plan_overwrites(
            bot_ctx(is_admin=True),
            [plan(mask=mask)],
            {CATEGORY: category()},
            {STAFF_ROLE: DEFAULT_STAFF_ALLOW},
        )
        self.assertEqual(
            writes,
            [
                OverwriteWrite(
                    CATEGORY, STAFF_ROLE, DEFAULT_STAFF_ALLOW & ~bits("MOVE_MEMBERS"), 0
                )
            ],
        )
        cut = [i for i in issues if i["code"] == "bits_not_authorized"]
        self.assertEqual(len(cut), 1)
        self.assertEqual(cut[0]["bits"], bits("MOVE_MEMBERS"))
        self.assertEqual(cut[0]["role_id"], STAFF_ROLE)

    def test_new_or_moved_private_child_not_managed(self) -> None:
        channels = self.channels(
            channel(PRIVATE, overwrites=[ow(GUILD, deny=bits("VIEW_CHANNEL"))]),
            channel(OUTSIDE),
        )
        writes, _ = plan_overwrites(
            bot_ctx(is_admin=True), [plan()], channels, ROLE_BITS
        )
        targets = {w.channel_id for w in writes}
        self.assertNotIn(PRIVATE, targets)
        self.assertIn(OUTSIDE, targets)
        self.assertNotIn(PRIVATE, managed_target_ids([plan()], list(channels.values())))

    def test_public_child_becoming_private_or_moving_in_stays_unapproved(self) -> None:
        child = channel(PRIVATE, parent=OTHER_CATEGORY)
        channels = self.channels(child)
        self.assertNotIn(PRIVATE, managed_target_ids([plan()], list(channels.values())))
        child["parent_id"] = CATEGORY
        child["permission_overwrites"] = [ow(GUILD, deny=bits("VIEW_CHANNEL"))]
        self.assertNotIn(PRIVATE, managed_target_ids([plan()], list(channels.values())))
        child["permission_overwrites"] = []
        self.assertIn(PRIVATE, managed_target_ids([plan()], list(channels.values())))
        child["permission_overwrites"] = [ow(GUILD, deny=bits("VIEW_CHANNEL"))]
        self.assertNotIn(PRIVATE, managed_target_ids([plan()], list(channels.values())))

    def test_unapproved_private_child_gets_stale_role_overwrites_removed(self) -> None:
        channels = self.channels(
            channel(
                PRIVATE,
                overwrites=[
                    ow(GUILD, deny=bits("VIEW_CHANNEL")),
                    ow(ADMIN_ROLE, allow=bits("VIEW_CHANNEL")),
                ],
            )
        )
        managed = managed_target_ids([plan()], list(channels.values()))
        strays = plan_stray_overwrites(
            list(channels.values()), managed, set(), {ADMIN_ROLE}
        )
        self.assertIn((PRIVATE, ADMIN_ROLE), strays)

    def test_explicit_private_child_approval_allows_target(self) -> None:
        channels = self.channels(
            channel(PRIVATE, overwrites=[ow(GUILD, deny=bits("VIEW_CHANNEL"))])
        )
        approved = CategoryPlan(
            CATEGORY,
            "active",
            DEFAULT_ADMIN_ALLOW,
            frozenset(),
            None,
            approved_private_channel_ids=frozenset({PRIVATE}),
        )
        writes, _ = plan_overwrites(
            bot_ctx(is_admin=True), [approved], channels, ROLE_BITS
        )
        self.assertIn(PRIVATE, {w.channel_id for w in writes})

    def test_excluded_children_never_targets(self) -> None:
        channels = self.channels(channel(PRIVATE))
        writes, _ = plan_overwrites(
            bot_ctx(is_admin=True),
            [plan(excluded=frozenset({PRIVATE}))],
            channels,
            {ADMIN_ROLE: DEFAULT_ADMIN_ALLOW},
        )
        self.assertNotIn(PRIVATE, {w.channel_id for w in writes})
        self.assertNotIn(
            PRIVATE,
            managed_target_ids(
                [plan(excluded=frozenset({PRIVATE}))], list(channels.values())
            ),
        )

    def test_removing_category_not_targeted(self) -> None:
        writes, _ = plan_overwrites(
            bot_ctx(is_admin=True),
            [plan(state="removing")],
            self.channels(),
            ROLE_BITS,
        )
        self.assertEqual(writes, [])

    def test_missing_category_reported(self) -> None:
        writes, issues = plan_overwrites(
            bot_ctx(is_admin=True), [plan()], {}, ROLE_BITS
        )
        self.assertEqual(writes, [])
        self.assertEqual(issues, [{"code": "category_missing", "channel_id": CATEGORY}])

    def test_voice_child_connect_deny_bot_cannot_edit(self) -> None:
        channels = self.channels()
        channels[TEAM_1]["permission_overwrites"] = [ow(BOT_ROLE, 0, CONNECT)]
        writes, issues = plan_overwrites(
            bot_ctx(), [plan()], channels, {STAFF_ROLE: DEFAULT_STAFF_ALLOW}
        )
        self.assertEqual([w.channel_id for w in writes], [CATEGORY])
        blocked = [i for i in issues if i["code"] == "bot_cannot_edit_channel"]
        self.assertEqual([i["channel_id"] for i in blocked], [TEAM_1])


class BotCanWriteTests(SimpleTestCase):
    def test_bot_can_write_admin(self) -> None:
        check = bot_can_write(
            bot_ctx(bits("ADMINISTRATOR"), is_admin=True),
            channel(TEAM_1),
            DEFAULT_ADMIN_ALLOW,
        )
        self.assertTrue(check.ok)
        self.assertEqual(check.write_allow, DEFAULT_ADMIN_ALLOW)
        self.assertEqual(check.missing, 0)
        self.assertEqual(check.blockers, [])

    def test_bot_can_write_owner(self) -> None:
        check = bot_can_write(
            bot_ctx(0, is_owner=True), channel(TEAM_1), DEFAULT_ADMIN_ALLOW
        )
        self.assertTrue(check.ok)
        self.assertEqual(check.write_allow, DEFAULT_ADMIN_ALLOW)

    def test_bot_can_write_explicit_manage_roles_overwrite(self) -> None:
        target = channel(TEAM_1, overwrites=[ow(BOT_ROLE, MR)])
        check = bot_can_write(bot_ctx(), target, DEFAULT_ADMIN_ALLOW)
        self.assertTrue(check.ok)
        self.assertEqual(check.write_allow, DEFAULT_ADMIN_ALLOW)

    def test_bot_can_write_member_overwrite_counts(self) -> None:
        target = channel(TEAM_1, overwrites=[ow(BOT, MR, kind=1)])
        check = bot_can_write(bot_ctx(), target, DEFAULT_ADMIN_ALLOW)
        self.assertEqual(check.write_allow, DEFAULT_ADMIN_ALLOW)

    def test_bot_can_write_strips_manage_roles(self) -> None:
        check = bot_can_write(bot_ctx(), channel(TEAM_1), DEFAULT_ADMIN_ALLOW)
        self.assertFalse(check.ok)
        self.assertEqual(check.write_allow, DEFAULT_ADMIN_ALLOW & ~MR)
        self.assertEqual(check.missing, MR)
        self.assertEqual(check.blockers, ["manage_permissions_requires_overwrite"])

    def test_bot_can_write_missing_bits_reported(self) -> None:
        guild_bits = BOT_GUILD_BITS & ~bits("DEAFEN_MEMBERS")
        check = bot_can_write(bot_ctx(guild_bits), channel(TEAM_1), DEFAULT_STAFF_ALLOW)
        self.assertFalse(check.ok)
        self.assertEqual(check.missing, bits("DEAFEN_MEMBERS"))
        self.assertEqual(
            check.write_allow, DEFAULT_STAFF_ALLOW & ~bits("DEAFEN_MEMBERS")
        )
        self.assertEqual(check.blockers, [])

    def test_bot_can_write_without_manage_roles_cannot_edit(self) -> None:
        check = bot_can_write(
            bot_ctx(BOT_GUILD_BITS & ~MR), channel(TEAM_1), DEFAULT_STAFF_ALLOW
        )
        self.assertFalse(check.ok)
        self.assertEqual(check.write_allow, 0)
        self.assertEqual(check.blockers, ["bot_cannot_edit_channel"])

    def test_voice_child_connect_deny_bot_cannot_edit(self) -> None:
        target = channel(TEAM_1, overwrites=[ow(BOT_ROLE, 0, CONNECT)])
        check = bot_can_write(bot_ctx(), target, DEFAULT_STAFF_ALLOW)
        self.assertFalse(check.ok)
        self.assertEqual(check.write_allow, 0)
        self.assertEqual(check.blockers, ["bot_cannot_edit_channel"])

    def test_text_channel_does_not_need_connect(self) -> None:
        target = channel(TEAM_1, type_=0, overwrites=[ow(BOT_ROLE, 0, CONNECT)])
        check = bot_can_write(bot_ctx(), target, bits("VIEW_CHANNEL"))
        self.assertTrue(check.ok)


class StrayAndInheritTests(SimpleTestCase):
    def test_stray_overwrites_child_moved_out_and_deleted_category(self) -> None:
        moved = channel(OUTSIDE, parent=None, overwrites=[ow(ADMIN_ROLE, 1)])
        orphan = channel(
            PRIVATE,
            parent=OTHER_CATEGORY,
            overwrites=[ow(STAFF_ROLE, 1), ow(OTHER_ROLE, 1)],
        )
        managed = channel(TEAM_1, overwrites=[ow(ADMIN_ROLE, 1)])
        listed = [category([ow(ADMIN_ROLE, 1)]), managed, moved, orphan]
        targets = managed_target_ids([plan()], listed)
        self.assertEqual(targets, {CATEGORY, TEAM_1})
        strays = plan_stray_overwrites(listed, targets, set(), {ADMIN_ROLE, STAFF_ROLE})
        self.assertEqual(set(strays), {(OUTSIDE, ADMIN_ROLE), (PRIVATE, STAFF_ROLE)})

    def test_stray_skips_excluded(self) -> None:
        excluded = channel(PRIVATE, overwrites=[ow(ADMIN_ROLE, 1)])
        self.assertEqual(
            plan_stray_overwrites([excluded], set(), {PRIVATE}, {ADMIN_ROLE}), []
        )

    def test_outside_overwrites_ignores_managed(self) -> None:
        listed = [
            category([ow(ADMIN_ROLE, 1)]),
            channel(TEAM_1, overwrites=[ow(ADMIN_ROLE, 1)]),
            channel(OUTSIDE, parent=None, overwrites=[ow(ADMIN_ROLE, 1)]),
            channel(PRIVATE, parent=None, overwrites=[ow(ADMIN_ROLE, 0, 1)]),
        ]
        self.assertEqual(
            outside_overwrites(ADMIN_ROLE, listed, {CATEGORY, TEAM_1}), [OUTSIDE]
        )


class HierarchyAndNamesTests(SimpleTestCase):
    def test_hierarchy_tie_break(self) -> None:
        self.assertTrue(hierarchy_ok(5, BOT_ROLE, 4, ADMIN_ROLE, False))
        self.assertFalse(hierarchy_ok(4, BOT_ROLE, 5, ADMIN_ROLE, False))
        self.assertTrue(hierarchy_ok(5, BOT_ROLE, 5, ADMIN_ROLE, False))
        self.assertFalse(hierarchy_ok(5, ADMIN_ROLE, 5, BOT_ROLE, False))
        self.assertFalse(hierarchy_ok(5, ADMIN_ROLE, 5, ADMIN_ROLE, False))
        self.assertFalse(hierarchy_ok(0, None, 1, ADMIN_ROLE, False))
        self.assertTrue(hierarchy_ok(0, None, 9, ADMIN_ROLE, True))
