"""Celery tasks that sync DF-managed Discord roles from the org roster.

Celery-safe: no model imports. Plans and results go through the internal
API; every Discord write goes through ``discord_api``.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from celery import shared_task

from discordbot.internal_client import server_management as internal_client
from discordbot.server_management import discord_api, reconcile
from discordbot.server_management.discord_api import DiscordWriteError, Err, Result
from discordbot.server_management.internal_schemas import (
    CategoryResult,
    HoldersRemaining,
    RevocationPlan,
    RevocationResult,
    RevocationStateValue,
    RoleMissing,
    SyncOutcome,
    SyncPlan,
    SyncResult,
)
from discordbot.server_management.ports import DiscordApi, ServerManagementClient
from telemetry.logging import get_logger
from user.tasks.avatar_refresh import _is_test_environment

log = get_logger(__name__)

LEASE_RETRY_COUNTDOWN_S = 15
MAX_LEASE_RETRIES = 20
REQUEUE_COUNTDOWN_S = 5
BEAT_STAGGER_S = 20
WRITE_BATCH = 10

Slot = Literal["admin", "staff"]
_SLOTS: tuple[Slot, ...] = ("admin", "staff")

_BOT_GONE = frozenset(
    {
        DiscordWriteError.bot_missing,
        DiscordWriteError.missing_access,
        DiscordWriteError.not_found,
        DiscordWriteError.not_in_guild,
    }
)
_BLOCKING = frozenset(
    {DiscordWriteError.missing_permissions, DiscordWriteError.missing_access}
)

_LOG = {"system": "discord", "subsystem": "server_management"}


def _now() -> datetime:
    return datetime.now(UTC)


def _read_failure(error: Err) -> str:
    if error.code in _BOT_GONE:
        return "bot_missing"
    return error.code.value


def _holders(members: list[dict[str, Any]], role_id: str | None) -> set[str]:
    if not role_id:
        return set()
    return {
        str(m["user"]["id"])
        for m in members
        if isinstance(m.get("user"), dict)
        and role_id in {str(r) for r in m.get("roles") or []}
    }


@dataclass
class _GuildRead:
    guild: dict[str, Any]
    bot_ctx: reconcile.BotCtx
    channels: list[dict[str, Any]]
    members: list[dict[str, Any]]


def _read_guild(
    api: DiscordApi, g: str, *, members_reason: str = "members_unavailable"
) -> _GuildRead | str:
    guild = api.get_guild(g)
    if isinstance(guild, Err):
        return _read_failure(guild)
    if str(guild.value.get("id")) != g:
        return "wrong_guild"
    bot_user = api.get_bot_user(g)
    if isinstance(bot_user, Err):
        return _read_failure(bot_user)
    bot_member = api.get_member(g, str(bot_user.value.get("id")))
    if isinstance(bot_member, Err):
        return _read_failure(bot_member)
    channels = api.list_channels(g)
    if isinstance(channels, Err):
        return _read_failure(channels)
    members = api.list_members(g)
    if isinstance(members, Err):
        return "bot_missing" if members.code in _BOT_GONE else members_reason
    bot_ctx = reconcile.build_bot_ctx(guild.value, bot_member.value, _now())
    if bot_ctx is None:
        return "malformed_snapshot"
    return _GuildRead(guild.value, bot_ctx, channels.value, members.value)


@dataclass
class _OrgSync:
    org_id: int
    plan: SyncPlan
    client: ServerManagementClient
    api: DiscordApi
    writes: int = 0
    stopped: bool = False
    errors: list[dict[str, Any]] = field(default_factory=list)
    blockers: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, int] = field(
        default_factory=lambda: {
            "added": 0,
            "removed": 0,
            "overwrites_written": 0,
            "stray_overwrites_removed": 0,
        }
    )

    def write(self, target: str, call: Callable[[], Result[Any]]) -> bool:
        if self.stopped:
            return False
        if self.writes and self.writes % WRITE_BATCH == 0:
            current = self.client.fetch_generation(self.org_id)
            if current != self.plan.generation:
                self.stopped = True
                log.info(
                    "dsm_sync_generation_advanced",
                    org_id=self.org_id,
                    generation=self.plan.generation,
                    current=current,
                    **_LOG,
                )
                return False
        self.writes += 1
        result = call()
        if isinstance(result, Err):
            self.errors.append(
                {
                    "code": result.code.value,
                    "detail": result.discord_code,
                    "target": target,
                }
            )
            return False
        return True


def _role_ids(plan: SyncPlan, present: set[str]) -> dict[Slot, str | None]:
    return {
        "admin": plan.admin_role_id if plan.admin_role_id in present else None,
        "staff": plan.staff_role_id if plan.staff_role_id in present else None,
    }


def _category_plans(plan: SyncPlan) -> list[reconcile.CategoryPlan]:
    return [
        reconcile.CategoryPlan(
            channel_id=c.channel_id,
            state=c.state,
            authorized_mask=c.authorized_mask,
            excluded_channel_ids=frozenset(c.excluded_channel_ids),
            lobby_channel_id=c.lobby_channel_id,
            approved_private_channel_ids=frozenset(c.approved_private_channel_ids),
        )
        for c in plan.categories
    ]


def _can_add(
    run: _OrgSync,
    read: _GuildRead,
    slot: Slot,
    role_id: str,
    origin: str | None,
) -> bool:
    blockers = reconcile.role_add_blockers(read.bot_ctx, role_id)
    if "role_has_permissions" in blockers and origin == "created":
        reset = run.write(
            role_id,
            lambda: run.api.edit_role(
                run.plan.guild_id or "",
                role_id,
                permissions="0",
                reason="reset DF role permissions",
            ),
        )
        if reset:
            blockers.remove("role_has_permissions")
    run.blockers.extend({"code": b, "role_id": role_id, "slot": slot} for b in blockers)
    return not blockers


def _unwanted_adopted_holders(
    run: _OrgSync,
    roles: dict[Slot, str | None],
    origins: dict[Slot, str | None],
    known: set[str],
) -> set[str]:
    adopted = {
        slot: role_id
        for slot, role_id in roles.items()
        if role_id and origins[slot] == "adopted" and role_id not in known
    }
    if not adopted:
        return set()
    desired: dict[Slot, set[str]] = {
        "admin": set(run.plan.desired_admin),
        "staff": set(run.plan.desired_staff) - set(run.plan.desired_admin),
    }
    fresh = run.api.list_members(run.plan.guild_id or "")
    unsafe: set[str] = set()
    for slot, role_id in adopted.items():
        if isinstance(fresh, Err) or _holders(fresh.value, role_id) - desired[slot]:
            unsafe.add(role_id)
            run.blockers.append(
                {"code": "holder_removal_failed", "role_id": role_id, "slot": slot}
            )
    return unsafe


def _failed_result(
    plan: SyncPlan, lease_id: str, started: datetime, reason: str, trigger: str
) -> SyncResult:
    return SyncResult(
        lease_id=lease_id,
        generation=plan.generation,
        started_at=started,
        finished_at=_now(),
        state="failed",
        summary={"trigger": trigger, "reason": reason, "errors": []},
        holders_remaining=None,
    )


def _sync_under_lease(
    org_id: int,
    trigger: str,
    lease_id: str,
    client: ServerManagementClient,
    api: DiscordApi,
) -> tuple[SyncResult | None, bool]:
    started = _now()
    plan = client.fetch_sync_plan(org_id)
    if not plan.available or not plan.guild_id:
        log.info("dsm_sync_plan_unavailable", org_id=org_id, **_LOG)
        return None, False
    g = plan.guild_id
    read = _read_guild(api, g)
    if isinstance(read, str):
        log.warning("dsm_sync_read_failed", org_id=org_id, reason=read, **_LOG)
        result = _failed_result(plan, lease_id, started, read, trigger)
        return result, _post(client, org_id, result, False)

    run = _OrgSync(org_id, plan, client, api)
    present_roles = {str(r["id"]) for r in read.guild.get("roles") or []}
    roles = _role_ids(plan, present_roles)
    origins: dict[Slot, str | None] = {
        "admin": plan.admin_role_origin,
        "staff": plan.staff_role_origin,
    }
    role_missing = RoleMissing(
        admin=bool(plan.admin_role_id) and roles["admin"] is None,
        staff=bool(plan.staff_role_id) and roles["staff"] is None,
    )
    enabled = plan.state == "enabled"
    can_add: dict[Slot, bool] = {
        slot: bool(enabled and role_id)
        and _can_add(run, read, slot, role_id, origins[slot])
        for slot, role_id in roles.items()
        if role_id
    }
    diff = reconcile.plan_role_sync(
        set(plan.desired_admin),
        set(plan.desired_staff),
        read.members,
        roles["admin"],
        roles["staff"],
        can_add_admin=can_add.get("admin", False),
        can_add_staff=can_add.get("staff", False),
    )
    holders = {slot: _holders(read.members, roles[slot]) for slot in _SLOTS}
    slot_of = {role_id: slot for slot, role_id in roles.items() if role_id}

    unsafe_roles: set[str] = set()
    for u, r in diff.remove:
        if run.write(
            f"member:{u}",
            lambda u=u, r=r: api.remove_member_role(g, u, r, "sync DF roles"),
        ):
            run.counts["removed"] += 1
            holders[slot_of[r]].discard(u)
        else:
            unsafe_roles.add(r)
            run.blockers.append(
                {"code": "holder_removal_failed", "role_id": r, "slot": slot_of[r]}
            )

    if enabled:
        unsafe_roles |= _unwanted_adopted_holders(run, roles, origins, unsafe_roles)

    channels_by_id = {
        str(c["id"]): c
        for c in read.channels
        if str(c.get("guild_id") or g) == g and c.get("id") is not None
    }
    categories = _category_plans(plan)
    present_active = [
        c for c in categories if c.state == "active" and c.channel_id in channels_by_id
    ]
    managed = reconcile.managed_target_ids(present_active, read.channels)
    excluded = {x for c in categories for x in c.excluded_channel_ids}
    failed_channels: dict[str, list[str]] = {}
    bits_not_authorized: list[dict[str, Any]] = []
    remaining_strays: set[tuple[str, str]] = set()

    if enabled:
        role_bits = {
            role_id: plan.admin_allow if slot == "admin" else plan.staff_allow
            for slot, role_id in roles.items()
            if role_id
        }
        role_bits = {r: bits for r, bits in role_bits.items() if r not in unsafe_roles}
        writes, issues = reconcile.plan_overwrites(
            read.bot_ctx, present_active, channels_by_id, role_bits
        )
        for issue in issues:
            if issue["code"] == "bits_not_authorized":
                bits_not_authorized.append(
                    {"category_id": issue["channel_id"], "bits": issue["bits"]}
                )
            elif issue["code"] != "category_missing":
                run.blockers.append(issue)
        for w in writes:
            if run.write(
                f"channel:{w.channel_id}",
                lambda w=w: api.put_role_overwrite(
                    w.channel_id, w.role_id, w.allow, w.deny, reason="apply DF roles"
                ),
            ):
                run.counts["overwrites_written"] += 1
            else:
                failed_channels.setdefault(w.channel_id, []).append(w.role_id)

        strays = reconcile.plan_stray_overwrites(
            read.channels, managed, excluded, set(slot_of)
        )
        for c, r in strays:
            if run.write(
                f"channel:{c}",
                lambda c=c, r=r: api.delete_role_overwrite(
                    c, r, "remove stray DF role override"
                ),
            ):
                run.counts["stray_overwrites_removed"] += 1
            else:
                remaining_strays.add((c, r))

        scope = managed | excluded
        for u, r in diff.add:
            if r in unsafe_roles:
                continue
            outside = set(reconcile.outside_overwrites(r, read.channels, scope))
            if outside & {c for c, role in remaining_strays if role == r}:
                if not any(
                    b["code"] == "role_has_overwrites" and b.get("role_id") == r
                    for b in run.blockers
                ):
                    run.blockers.append(
                        {
                            "code": "role_has_overwrites",
                            "role_id": r,
                            "slot": slot_of[r],
                        }
                    )
                continue
            if run.write(
                f"member:{u}",
                lambda u=u, r=r: api.add_member_role(g, u, r, "sync DF roles"),
            ):
                run.counts["added"] += 1
                holders[slot_of[r]].add(u)

    category_results = _category_results(
        categories,
        channels_by_id,
        read.channels,
        failed_channels,
        remaining_strays,
        enabled and not run.stopped,
    )
    state: SyncOutcome = (
        "partial" if run.errors or run.blockers or run.stopped else "ok"
    )
    summary: dict[str, Any] = {
        "trigger": trigger,
        **run.counts,
        "skipped_unlinked": len(plan.skipped_unlinked),
        "skipped_unverified_link": len(plan.skipped_unverified_link),
        "skipped_not_in_guild": len(diff.skipped_not_in_guild),
        "bits_not_authorized": bits_not_authorized,
        "errors": run.errors,
        "blockers": run.blockers,
    }
    if run.stopped:
        summary["stopped"] = "generation_advanced"
    result = SyncResult(
        lease_id=lease_id,
        generation=plan.generation,
        started_at=started,
        finished_at=_now(),
        state=state,
        summary=summary,
        role_missing=role_missing,
        categories=category_results,
        holders_remaining=HoldersRemaining(
            admin=len(holders["admin"]), staff=len(holders["staff"])
        ),
    )
    log.info(
        "dsm_sync_finished",
        org_id=org_id,
        outcome=state,
        generation=plan.generation,
        writes=run.writes,
        errors=len(run.errors),
        **run.counts,
        **_LOG,
    )
    return result, _post(client, org_id, result, run.stopped)


def _category_results(
    categories: list[reconcile.CategoryPlan],
    channels_by_id: dict[str, dict[str, Any]],
    channels: list[dict[str, Any]],
    failed_channels: dict[str, list[str]],
    remaining_strays: set[tuple[str, str]],
    complete: bool,
) -> list[CategoryResult]:
    results: list[CategoryResult] = []
    for category in categories:
        present = category.channel_id in channels_by_id
        if category.state == "active":
            if not present:
                results.append(
                    CategoryResult(channel_id=category.channel_id, state="missing")
                )
                continue
            ids = {category.channel_id} | {
                str(c["id"])
                for c in channels
                if str(c.get("parent_id") or "") == category.channel_id
            }
            failed = sorted(set(failed_channels) & ids)
            results.append(
                CategoryResult(
                    channel_id=category.channel_id,
                    state="applied",
                    error={"failed_channel_ids": failed} if failed else None,
                )
            )
            continue
        if not complete:
            continue
        ids = {category.channel_id} | {
            str(c["id"])
            for c in channels
            if str(c.get("parent_id") or "") == category.channel_id
        }
        if not present or not any(c in ids for c, _ in remaining_strays):
            results.append(
                CategoryResult(channel_id=category.channel_id, state="removed")
            )
    return results


def _post(
    client: ServerManagementClient, org_id: int, result: SyncResult, stopped: bool
) -> bool:
    response = client.post_sync_result(org_id, result)
    if response is None:
        log.warning("dsm_sync_result_post_failed", org_id=org_id, **_LOG)
        return False
    return stopped or response.requeue


def _requeue_sync(org_id: int, reason: str, attempt: int, countdown: int) -> None:
    sync_org_discord_management.apply_async(
        args=[org_id, reason], kwargs={"attempt": attempt}, countdown=countdown
    )


def run_org_sync(
    org_id: int,
    reason: str,
    *,
    attempt: int = 0,
    client: ServerManagementClient = internal_client,
    api: DiscordApi = discord_api,
) -> SyncResult | None:
    client.clear_pending(org_id)
    lease = client.acquire_lease(org_id)
    if lease is None:
        log.warning("dsm_sync_lease_unavailable", org_id=org_id, **_LOG)
        return None
    if not lease.acquired or not lease.lease_id:
        if attempt < MAX_LEASE_RETRIES:
            _requeue_sync(org_id, reason, attempt + 1, LEASE_RETRY_COUNTDOWN_S)
        log.info("dsm_sync_lease_held", org_id=org_id, attempt=attempt, **_LOG)
        return None
    try:
        result, requeue = _sync_under_lease(org_id, reason, lease.lease_id, client, api)
    finally:
        client.release_lease(org_id, lease.lease_id)
    if requeue:
        _requeue_sync(org_id, reason, 0, REQUEUE_COUNTDOWN_S)
    return result


def _revoke_under_lease(
    plan: RevocationPlan, lease_id: str, api: DiscordApi
) -> RevocationResult:
    g, r = plan.guild_id or "", plan.role_id or ""

    def finish(
        state: RevocationStateValue,
        holders: int | None,
        error: dict[str, Any] | None = None,
    ) -> RevocationResult:
        return RevocationResult(
            lease_id=lease_id, state=state, holders_remaining=holders, error=error
        )

    read = _read_guild(api, g)
    if isinstance(read, str):
        state: RevocationStateValue = (
            "bot_missing" if read == "bot_missing" else "pending"
        )
        return finish(state, None, {"code": read})
    role_present = r in {str(x["id"]) for x in read.guild.get("roles") or []}
    blocked: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    def attempt(target: str, result: Result[Any]) -> None:
        if isinstance(result, Err) and result.code is not DiscordWriteError.not_found:
            entry = {"code": result.code.value, "target": target}
            (blocked if result.code in _BLOCKING else errors).append(entry)

    if role_present:
        if not reconcile.hierarchy_ok(
            read.bot_ctx.top_position,
            read.bot_ctx.top_role_id,
            next((x.position for x in read.bot_ctx.roles if x.id == r), 0),
            r,
            read.bot_ctx.is_owner,
        ):
            blocked.append({"code": "role_above_bot", "target": f"role:{r}"})
        for u in sorted(_holders(read.members, r)):
            attempt(f"member:{u}", api.remove_member_role(g, u, r, "revoke DF role"))
        for channel in read.channels:
            channel_id = str(channel["id"])
            if str(channel.get("guild_id") or g) != g:
                continue
            if reconcile.has_role_overwrite(channel, r):
                attempt(
                    f"channel:{channel_id}",
                    api.delete_role_overwrite(channel_id, r, "revoke DF role"),
                )
        if plan.delete_role and plan.origin == "created":
            deleted = api.delete_role(g, r, "delete DF role")
            attempt(f"role:{r}", deleted)
            role_present = isinstance(deleted, Err) and (
                deleted.code is not DiscordWriteError.not_found
            )
    fresh = api.list_members(g)
    if isinstance(fresh, Err):
        return finish("pending", None, {"code": "members_unavailable"})
    remaining = len(_holders(fresh.value, r)) if role_present else 0
    if (
        remaining == 0
        and not blocked
        and not errors
        and not (plan.delete_role and plan.origin == "created" and role_present)
    ):
        return finish("done", 0)
    if blocked:
        return finish("blocked", remaining, {"blockers": blocked, "errors": errors})
    return finish("pending", remaining, {"errors": errors} if errors else None)


def _requeue_revocation(revocation_id: int, attempt: int, countdown: int) -> None:
    revoke_discord_role.apply_async(
        args=[revocation_id], kwargs={"attempt": attempt}, countdown=countdown
    )


def run_revocation(
    revocation_id: int,
    *,
    attempt: int = 0,
    client: ServerManagementClient = internal_client,
    api: DiscordApi = discord_api,
) -> RevocationResult | None:
    plan = client.fetch_revocation_plan(revocation_id)
    if not plan.available or not plan.guild_id or not plan.role_id:
        log.info("dsm_revocation_plan_unavailable", revocation_id=revocation_id, **_LOG)
        return None
    lease = client.acquire_revocation_lease(revocation_id)
    if lease is None:
        return None
    if not lease.acquired or not lease.lease_id:
        if attempt < MAX_LEASE_RETRIES:
            _requeue_revocation(revocation_id, attempt + 1, LEASE_RETRY_COUNTDOWN_S)
        return None
    try:
        result = _revoke_under_lease(plan, lease.lease_id, api)
        posted = client.post_revocation_result(revocation_id, result)
    finally:
        client.release_revocation_lease(revocation_id, lease.lease_id)
    log.info(
        "dsm_revocation_finished",
        revocation_id=revocation_id,
        org_id=plan.org_id,
        guild_id=plan.guild_id,
        state=result.state,
        holders_remaining=result.holders_remaining,
        posted=posted,
        **_LOG,
    )
    return result


@shared_task(ignore_result=True, soft_time_limit=240, time_limit=300)
def sync_org_discord_management(org_id: int, reason: str, attempt: int = 0) -> None:
    if _is_test_environment():
        return
    run_org_sync(org_id, reason, attempt=attempt)


@shared_task(ignore_result=True, soft_time_limit=240, time_limit=300)
def revoke_discord_role(revocation_id: int, attempt: int = 0) -> None:
    if _is_test_environment():
        return
    run_revocation(revocation_id, attempt=attempt)


@shared_task(ignore_result=True, soft_time_limit=240, time_limit=300)
def sync_all_discord_management() -> None:
    if _is_test_environment():
        return
    listing = internal_client.fetch_org_ids()
    if listing is None:
        log.warning("dsm_sync_all_listing_unavailable", **_LOG)
        return
    for i, org_id in enumerate(listing.org_ids):
        sync_org_discord_management.apply_async(
            args=[org_id, "beat"], countdown=i * BEAT_STAGGER_S
        )
    offset = len(listing.org_ids)
    for j, revocation_id in enumerate(listing.revocation_ids):
        revoke_discord_role.apply_async(
            args=[revocation_id], countdown=(offset + j) * BEAT_STAGGER_S
        )
    log.info(
        "dsm_sync_all_fanned_out",
        orgs=len(listing.org_ids),
        revocations=len(listing.revocation_ids),
        **_LOG,
    )
