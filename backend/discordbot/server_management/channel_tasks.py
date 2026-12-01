"""Celery tasks that create, remove and clean up DF team voice channels.

Celery-safe: no model imports. Plans, records and occupancy go through the
internal API; every Discord write goes through ``discord_api``.
"""

import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import wraps
from typing import Any

from celery import shared_task

from discordbot.internal_client import team_channels as internal_client
from discordbot.server_management import discord_api, reconcile, reconcile_channels
from discordbot.server_management.constants import (
    CATEGORY_CHILD_LIMIT,
    MAX_DELETE_ATTEMPTS,
)
from discordbot.server_management.discord_api import DiscordWriteError, Err
from discordbot.server_management.internal_schemas_channels import (
    ChannelEpoch,
    ChannelPlan,
    ChannelPlanMember,
    ChannelPlanRecord,
    JobState,
    JobUpdate,
    OccupancyEntry,
    RecordState,
    RecordUpdate,
    WriteFenceRequest,
)
from discordbot.server_management.ports_channels import DiscordApi, TeamChannelsClient
from telemetry.logging import get_logger
from user.tasks.avatar_refresh import _is_test_environment

log = get_logger(__name__)

VOICE_TYPE = 2
STALE_CLAIM_AFTER = timedelta(minutes=15)
OCCUPANCY_FRESH_FOR = timedelta(minutes=2)
CLOCK_SKEW = timedelta(seconds=30)
DELETE_RETRY_AFTER = timedelta(minutes=15)
RECORD_ATTEMPTS = 3
RECORD_BACKOFF_S = (0.5, 1.0)

type Channel = dict[str, Any]

_STOP_CREATE = frozenset(
    {DiscordWriteError.category_full, DiscordWriteError.guild_channel_limit}
)
_BOT_GONE = frozenset(
    {
        DiscordWriteError.bot_missing,
        DiscordWriteError.missing_access,
        DiscordWriteError.not_found,
        DiscordWriteError.not_in_guild,
    }
)
_REMOVABLE = ("active", "pending_delete")
CREATE_ATTEMPTED = "create_attempted"
_LOG = {"system": "discord", "subsystem": "server_management"}


def _now() -> datetime:
    return datetime.now(UTC)


def post_job_update(
    client: TeamChannelsClient, job_id: str | None, update: JobUpdate
) -> None:
    if job_id is not None and not client.post_job(job_id, update):
        log.debug(
            "dsm_job_update_not_stored", job_id=job_id, state=update.state, **_LOG
        )


def _record(client: TeamChannelsClient, update: RecordUpdate) -> bool:
    for attempt in range(RECORD_ATTEMPTS):
        response = client.post_record_updates([update])
        if response is not None:
            return update.id in response.applied
        if attempt < len(RECORD_BACKOFF_S):
            time.sleep(RECORD_BACKOFF_S[attempt])
    log.warning(
        "dsm_channel_record_failed", record_id=update.id, state=update.state, **_LOG
    )
    return False


def _owner_key(record: ChannelPlanRecord) -> dict[str, Any]:
    return {
        "record_id": record.id,
        "kind": record.kind,
        "team_pk": record.team_pk,
        "event_team_pk": record.event_team_pk,
    }


def _children(channels: list[Channel], category_id: str) -> list[Channel]:
    return [c for c in channels if str(c.get("parent_id") or "") == category_id]


def _is_stale_claim(record: ChannelPlanRecord, now: datetime) -> bool:
    return (
        record.state == "creating"
        and record.channel_id is None
        and record.claimed_at is not None
        and record.claimed_at <= now - STALE_CLAIM_AFTER
    )


def _is_recoverable(record: ChannelPlanRecord, now: datetime) -> bool:
    return (
        record.state in ("creating", "pending_delete")
        and record.channel_id is None
        and record.claimed_at is not None
        and record.claimed_at <= now - STALE_CLAIM_AFTER
    )


def write_allowed(
    client: TeamChannelsClient,
    epoch: ChannelEpoch | None,
    lease_id: str | None,
    category_ids: list[str],
) -> bool:
    if epoch is None or lease_id is None or not all(category_ids):
        return False
    return client.check_write_fence(
        WriteFenceRequest(epoch=epoch, lease_id=lease_id, category_ids=category_ids)
    )


def _read_code(error: Err) -> str:
    return "bot_missing" if error.code in _BOT_GONE else error.code.value


@dataclass
class BotRead:
    bot_ctx: reconcile.BotCtx
    channels: list[Channel]


def read_bot(api: DiscordApi, g: str) -> BotRead | str:
    guild = api.get_guild(g)
    if isinstance(guild, Err):
        return _read_code(guild)
    if str(guild.value.get("id")) != g:
        return "wrong_guild"
    bot_user = api.get_bot_user(g)
    if isinstance(bot_user, Err):
        return _read_code(bot_user)
    bot_member = api.get_member(g, str(bot_user.value.get("id")))
    if isinstance(bot_member, Err):
        return _read_code(bot_member)
    channels = api.list_channels(g)
    if isinstance(channels, Err):
        return _read_code(channels)
    bot_ctx = reconcile.build_bot_ctx(guild.value, bot_member.value, _now())
    if bot_ctx is None:
        return "malformed_snapshot"
    return BotRead(bot_ctx, channels.value)


@dataclass
class _Job:
    job_id: str | None
    client: TeamChannelsClient
    api: DiscordApi
    lease_id: str | None = None
    epoch: ChannelEpoch | None = None
    epochs: dict[int, ChannelEpoch] = field(default_factory=dict)
    report: list[dict[str, Any]] = field(default_factory=list)
    done: int = 0
    total: int = 0
    failed: int = 0

    def progress(self) -> None:
        post_job_update(
            self.client,
            self.job_id,
            JobUpdate(state="running", progress=self.done, total=self.total),
        )

    def finish(self, error: str | None = None) -> JobUpdate:
        state: JobState
        if error is not None:
            state = "failed"
        elif self.failed:
            state = "partial" if self.done else "failed"
        else:
            state = "done"
        update = JobUpdate(
            state=state,
            progress=self.done,
            total=self.total,
            report=self.report,
            error=error,
            release_scope=True,
        )
        post_job_update(self.client, self.job_id, update)
        return update

    def allowed(self, category_ids: list[str], record_id: int | None = None) -> bool:
        epoch = self.epochs.get(record_id) if record_id is not None else self.epoch
        return write_allowed(self.client, epoch, self.lease_id, category_ids)


def _team_name(plan: ChannelPlan, record: ChannelPlanRecord) -> str:
    for team in plan.teams:
        if (record.team_pk is not None and team.team_pk == record.team_pk) or (
            record.event_team_pk is not None
            and team.event_team_pk == record.event_team_pk
        ):
            return team.name
    return record.name


def _role_overwrite(channel: Channel, role_id: str) -> tuple[int, int] | None:
    for o in channel.get("permission_overwrites") or []:
        if str(o.get("id")) == role_id and int(o.get("type") or 0) == 0:
            return int(o.get("allow") or 0), int(o.get("deny") or 0)
    return None


def _apply_df_overwrites(
    job: _Job,
    plan: ChannelPlan,
    bot_ctx: reconcile.BotCtx,
    channel: Channel,
    entry: dict[str, Any],
) -> None:
    for role in plan.role_overwrites:
        if _role_overwrite(channel, role.role_id) == (role.allow, 0):
            continue
        if not job.allowed([plan.category_id or ""]):
            entry.setdefault("overwrite_skipped", []).append(role.role_id)
            continue
        if not reconcile.bot_can_write(bot_ctx, channel, role.allow).ok:
            entry.setdefault("overwrite_skipped", []).append(role.role_id)
            continue
        result = job.api.put_role_overwrite(
            str(channel["id"]), role.role_id, role.allow, 0, reason="DF role access"
        )
        if isinstance(result, Err):
            entry.setdefault("overwrite_failed", []).append(role.role_id)


def _create_one(
    job: _Job,
    plan: ChannelPlan,
    record: ChannelPlanRecord,
    bot_ctx: reconcile.BotCtx,
    taken: set[str],
    unclaimed: dict[str, str],
) -> DiscordWriteError | None:
    base = record.name if record.kind == "lobby_voice" else _team_name(plan, record)
    entry = _owner_key(record)
    folded = (base.strip() or reconcile_channels.FALLBACK_CHANNEL_NAME)[
        : reconcile_channels.CHANNEL_NAME_MAX
    ].casefold()
    if folded in unclaimed:
        entry["unclaimed_same_name"] = unclaimed[folded]
    name = reconcile_channels.dedupe_channel_name(base, taken)
    attempted = RecordUpdate(
        id=record.id,
        state="creating",
        name=name,
        last_error={"code": CREATE_ATTEMPTED},
    )
    if not _record(job.client, attempted):
        entry["outcome"] = "record_failed"
        job.failed += 1
        job.report.append(entry)
        return None
    if not job.allowed([plan.category_id or ""]):
        _record(
            job.client,
            RecordUpdate(
                id=record.id, state="deleted", last_error={"code": "authority_changed"}
            ),
        )
        return DiscordWriteError.auth
    created = job.api.create_channel(
        plan.guild_id or "",
        name=name,
        type=VOICE_TYPE,
        parent_id=plan.category_id or "",
        user_limit=record.user_limit,
        reason="team voice channel",
    )
    if isinstance(created, Err):
        entry.update(outcome=created.code.value, name=name)
        job.failed += 1
        job.report.append(entry)
        ambiguous = created.code is DiscordWriteError.http_error and (
            created.http_status is None or created.http_status >= 500
        )
        _record(
            job.client,
            RecordUpdate(
                id=record.id,
                state="creating" if ambiguous else "deleted",
                last_error={"code": CREATE_ATTEMPTED, "error": created.code.value}
                if ambiguous
                else {"code": created.code.value},
            ),
        )
        return created.code if created.code in _STOP_CREATE else None
    channel = created.value
    channel_id = str(channel["id"])
    taken.add(name)
    recorded = _record(
        job.client,
        RecordUpdate(
            id=record.id,
            state="active",
            channel_id=channel_id,
            name=name,
            last_error={},
        ),
    )
    entry.update(
        outcome="created" if recorded else "record_failed",
        channel_id=channel_id,
        name=name,
    )
    if recorded:
        job.done += 1
    else:
        job.failed += 1
    _apply_df_overwrites(job, plan, bot_ctx, channel, entry)
    job.report.append(entry)
    return None


def _release(job: _Job, records: list[ChannelPlanRecord], code: str) -> None:
    for record in records:
        _record(
            job.client,
            RecordUpdate(id=record.id, state="deleted", last_error={"code": code}),
        )


def scope_locked(fn: Callable[..., JobUpdate]) -> Callable[..., JobUpdate]:
    @wraps(fn)
    def wrapped(
        job_id: str | None,
        scope_kind: str,
        scope_id: int,
        *args: Any,
        client: TeamChannelsClient = internal_client,
        api: DiscordApi = discord_api,
        **kwargs: Any,
    ) -> JobUpdate:
        lease = client.acquire_scope_lease(scope_kind, scope_id)
        if lease is None or not lease.acquired or lease.lease_id is None:
            return _Job(job_id, client, api).finish("sync_in_progress")
        try:
            return fn(
                job_id,
                scope_kind,
                scope_id,
                *args,
                client=client,
                api=api,
                lease_id=lease.lease_id,
                **kwargs,
            )
        finally:
            client.release_scope_lease(scope_kind, scope_id, lease.lease_id)

    return wrapped


@scope_locked
def run_create(
    job_id: str,
    scope_kind: str,
    scope_id: int,
    category_id: str,
    claim_ids: list[int],
    create_lobby: bool,
    *,
    client: TeamChannelsClient = internal_client,
    api: DiscordApi = discord_api,
    lease_id: str | None = None,
) -> JobUpdate:
    job = _Job(job_id, client, api, lease_id=lease_id)
    post_job_update(client, job_id, JobUpdate(state="running"))
    plan = client.fetch_channel_plan(scope_kind, scope_id, category_id, job_id=job_id)
    job.epoch = plan.epoch
    if not plan.available or not plan.guild_id or plan.category_id != category_id:
        return job.finish("plan_unavailable")
    now = _now()
    wanted = set(claim_ids)
    targets = [
        r
        for r in plan.records
        if r.state == "creating"
        and r.channel_id is None
        and r.parent_id == category_id
        and (r.id in wanted or _is_stale_claim(r, now))
    ]
    skip_lobby = not create_lobby or bool(plan.lobby_channel_id)
    if skip_lobby:
        _release(
            job,
            [
                r
                for r in targets
                if r.kind == "lobby_voice" and not _is_stale_claim(r, now)
            ],
            "lobby_not_requested",
        )
        targets = [
            r for r in targets if r.kind != "lobby_voice" or _is_stale_claim(r, now)
        ]
    read = read_bot(api, plan.guild_id)
    if isinstance(read, str):
        _release(job, [r for r in targets if r.id in wanted], read)
        return job.finish(read)
    category = next((c for c in read.channels if str(c["id"]) == category_id), None)
    if not reconcile_channels.live_category(category, plan.guild_id, category_id):
        _release(job, [r for r in targets if r.id in wanted], "category_missing")
        return job.finish("category_missing")
    children = _children(read.channels, category_id)
    bound = set(plan.recorded_channel_ids)
    pending: list[ChannelPlanRecord] = []
    for record in targets:
        if _is_stale_claim(record, now) or record.creation_started:
            _record(
                client,
                RecordUpdate(
                    id=record.id,
                    state="creating",
                    last_error={
                        "code": CREATE_ATTEMPTED,
                        "reason": "ownership_unverified",
                    }
                    if record.creation_started
                    else {"code": "ownership_unverified"},
                ),
            )
            job.report.append({**_owner_key(record), "outcome": "ownership_unverified"})
            job.failed += 1
        else:
            pending.append(record)
    job.total = len(targets)
    if len(children) + len(pending) > CATEGORY_CHILD_LIMIT:
        _release(job, pending, "category_full")
        return job.finish("category_full")
    inherit = reconcile_channels.inherit_ok(read.bot_ctx, category)
    if inherit and pending:
        _release(job, pending, "category_overwrites_exceed_bot")
        job.report.append(
            {
                "outcome": "category_overwrites_exceed_bot",
                "overwrites": [
                    {"id": target, "bits": str(bits)} for target, bits in inherit
                ],
            }
        )
        return job.finish("category_overwrites_exceed_bot")
    taken = {str(c.get("name") or "") for c in children}
    unclaimed = {
        str(c.get("name") or "").casefold(): str(c["id"])
        for c in children
        if str(c["id"]) not in bound
    }
    pending.sort(key=lambda r: (r.kind == "lobby_voice", r.id))
    for i, record in enumerate(pending):
        stop = _create_one(job, plan, record, read.bot_ctx, taken, unclaimed)
        if stop is not None:
            _release(job, pending[i + 1 :], stop.value)
            return job.finish(stop.value)
        job.progress()
    log.info(
        "dsm_team_channels_created",
        scope=scope_kind,
        scope_id=scope_id,
        created=job.done,
        failed=job.failed,
        **_LOG,
    )
    return job.finish()


@dataclass
class _GuildChannels:
    api: DiscordApi
    guild_id: str
    cached: list[Channel] | None = None
    failed: bool = False

    def get(self) -> list[Channel] | None:
        if self.cached is None and not self.failed:
            result = self.api.list_channels(self.guild_id)
            if isinstance(result, Err):
                self.failed = True
            else:
                self.cached = result.value
        return self.cached


def _occupancy_state(entry: OccupancyEntry | None, now: datetime) -> str:
    if entry is None or not (
        now - OCCUPANCY_FRESH_FOR <= entry.observed_at <= now + CLOCK_SKEW
    ):
        return "occupancy_unknown"
    return "empty" if entry.member_count == 0 else "occupied"


def _retry_update(
    record: ChannelPlanRecord, attempts: int, code: str, now: datetime
) -> RecordUpdate:
    attempts += 1
    state: RecordState = (
        "abandoned" if attempts >= MAX_DELETE_ATTEMPTS else "pending_delete"
    )
    return RecordUpdate(
        id=record.id,
        state=state,
        delete_attempts=attempts,
        delete_after=now + DELETE_RETRY_AFTER,
        last_error={
            "code": code,
            **({"delete_intent": record.delete_intent} if record.delete_intent else {}),
        },
    )


def _clear_team_mutes(
    job: _Job,
    g: str,
    members: list[ChannelPlanMember],
    managed: set[str],
    excluded: set[str],
    guild: _GuildChannels,
    entry: dict[str, Any],
    record_id: int,
) -> None:
    if not members or not managed:
        return
    channels = guild.get() or []
    by_id = {str(c["id"]): c for c in channels}
    for member in members:
        if not member.discord_id:
            continue
        state = job.api.get_voice_state(g, member.discord_id)
        if isinstance(state, Err):
            continue
        current = str(state.value.get("channel_id") or "")
        if not reconcile_channels.authorized_voice_channel(
            by_id.get(current), g, managed, excluded
        ):
            continue
        parent_id = str(by_id[current].get("parent_id") or "")
        if not job.allowed([parent_id], record_id):
            entry.setdefault("unmute_failed", []).append(member.user_pk)
            continue
        cleared = job.api.clear_server_mute(
            g, member.discord_id, "team channel removed"
        )
        if isinstance(cleared, Err):
            entry.setdefault("unmute_failed", []).append(member.user_pk)


def _remove_records(
    job: _Job,
    records: list[ChannelPlanRecord],
    *,
    manual: bool,
    members_by_record: dict[int, list[ChannelPlanMember]],
    managed_by_guild: dict[str, set[str]],
    excluded_by_guild: dict[str, set[str]],
    approved_by_guild: dict[str, set[str]],
) -> None:
    now = _now()
    by_guild: dict[str, list[ChannelPlanRecord]] = defaultdict(list)
    for record in records:
        if manual:
            record = record.model_copy(update={"delete_intent": "manual"})
        by_guild[record.guild_id].append(record)
    for g, group in sorted(by_guild.items()):
        guild = _GuildChannels(job.api, g)
        ids = [r.channel_id for r in group if r.channel_id]
        occupancy = job.client.fetch_occupancy(ids) if ids else {}
        for record in group:
            entry = _owner_key(record)
            update = _remove_one(
                job,
                record,
                guild,
                occupancy,
                now,
                manual=manual,
                members=members_by_record.get(record.id, []),
                managed=managed_by_guild.get(g, set()),
                excluded=excluded_by_guild.get(g, set()),
                approved=approved_by_guild.get(g, set()),
                entry=entry,
            )
            if update is None:
                job.report.append(entry)
                continue
            recorded = _record(job.client, update)
            entry.setdefault("outcome", update.state)
            if not recorded:
                entry["outcome"] = "record_failed"
            if update.state in ("deleted", "missing", "active") and recorded:
                job.done += 1
            elif entry["outcome"] != "skipped":
                job.failed += 1
            job.report.append(entry)
            job.progress()


def _remove_one(
    job: _Job,
    record: ChannelPlanRecord,
    guild: _GuildChannels,
    occupancy: dict[str, OccupancyEntry | None] | None,
    now: datetime,
    *,
    manual: bool,
    members: list[ChannelPlanMember],
    managed: set[str],
    excluded: set[str],
    approved: set[str],
    entry: dict[str, Any],
) -> RecordUpdate | None:
    attempts = 0 if manual else record.delete_attempts
    channel_id = record.channel_id
    if channel_id is None:
        if not _is_recoverable(record, now):
            entry["outcome"] = "skipped"
            return None
        entry["outcome"] = "ownership_unverified"
        unresolved = record.creation_started and record.state == "creating"
        return RecordUpdate(
            id=record.id,
            state="creating" if unresolved else "abandoned",
            last_error={"code": CREATE_ATTEMPTED, "reason": "ownership_unverified"}
            if unresolved
            else {"code": "ownership_unverified"},
        )
    entry["channel_id"] = channel_id
    fetched = job.api.get_channel(channel_id)
    if isinstance(fetched, Err):
        if fetched.code is DiscordWriteError.not_found:
            return RecordUpdate(id=record.id, state="missing")
        entry["outcome"] = _read_code(fetched)
        return _retry_update(record, attempts, _read_code(fetched), now)
    live = fetched.value
    if str(
        live.get("id")
    ) != channel_id or not reconcile_channels.authorized_voice_channel(
        live, record.guild_id, managed, excluded, record.parent_id, approved=approved
    ):
        entry["outcome"] = "channel_not_authorized"
        return _retry_update(record, attempts, "channel_not_authorized", now)
    status = _occupancy_state((occupancy or {}).get(channel_id), _now())
    if status != "empty":
        entry["outcome"] = status
        return _retry_update(record, attempts, status, now)
    if not job.allowed([record.parent_id], record.id):
        entry["outcome"] = "authority_changed"
        return _retry_update(record, attempts, "authority_changed", now)
    if record.kind == "team_voice":
        _clear_team_mutes(
            job, record.guild_id, members, managed, excluded, guild, entry, record.id
        )
    latest = job.client.fetch_occupancy([channel_id])
    checked_at = _now()
    status = _occupancy_state((latest or {}).get(channel_id), checked_at)
    if status != "empty":
        entry["outcome"] = status
        return _retry_update(record, attempts, status, checked_at)
    live = job.api.get_channel(channel_id)
    if isinstance(live, Err):
        if live.code is DiscordWriteError.not_found:
            return RecordUpdate(id=record.id, state="missing")
        code = _read_code(live)
        entry["outcome"] = code
        return _retry_update(record, attempts, code, checked_at)
    if str(
        live.value.get("id")
    ) != channel_id or not reconcile_channels.authorized_voice_channel(
        live.value,
        record.guild_id,
        managed,
        excluded,
        record.parent_id,
        approved=approved,
    ):
        entry["outcome"] = "channel_not_authorized"
        return _retry_update(record, attempts, "channel_not_authorized", checked_at)
    if not job.allowed([record.parent_id], record.id):
        entry["outcome"] = "authority_changed"
        return _retry_update(record, attempts, "authority_changed", checked_at)
    deleted = job.api.delete_channel(channel_id, "team voice channel removed")
    if isinstance(deleted, Err) and deleted.code is not DiscordWriteError.not_found:
        entry["outcome"] = deleted.code.value
        return _retry_update(record, attempts, deleted.code.value, now)
    return RecordUpdate(id=record.id, state="deleted")


def _members_by_record(plan: ChannelPlan) -> dict[int, list[ChannelPlanMember]]:
    by_team: dict[tuple[int | None, int | None], list[ChannelPlanMember]] = {
        (t.team_pk, t.event_team_pk): t.members for t in plan.teams
    }
    return {
        r.id: by_team.get((r.team_pk, r.event_team_pk), [])
        for r in plan.records
        if r.kind == "team_voice"
    }


@scope_locked
def run_remove(
    job_id: str | None,
    scope_kind: str,
    scope_id: int,
    auto: bool = False,
    record_ids: list[int] | None = None,
    *,
    client: TeamChannelsClient = internal_client,
    api: DiscordApi = discord_api,
    lease_id: str | None = None,
) -> JobUpdate:
    job = _Job(job_id, client, api, lease_id=lease_id)
    post_job_update(client, job_id, JobUpdate(state="running"))
    plan = client.fetch_channel_plan(scope_kind, scope_id, job_id=job_id)
    job.epochs = {r.id: plan.epoch for r in plan.records if plan.epoch is not None}
    if not plan.available:
        return job.finish("plan_unavailable")
    now = _now()
    states = _REMOVABLE if auto else (*_REMOVABLE, "abandoned")
    wanted = set(record_ids) if record_ids is not None else None
    records = [
        r
        for r in plan.records
        if (wanted is None or r.id in wanted)
        and (r.state in states or _is_recoverable(r, now))
        and not (auto and r.delete_attempts >= MAX_DELETE_ATTEMPTS)
    ]
    job.total = len(records)
    _remove_records(
        job,
        records,
        manual=not auto,
        members_by_record=_members_by_record(plan),
        managed_by_guild={plan.guild_id or "": set(plan.managed_category_ids)},
        excluded_by_guild={plan.guild_id or "": set(plan.excluded_channel_ids)},
        approved_by_guild={plan.guild_id or "": set(plan.approved_private_channel_ids)},
    )
    log.info(
        "dsm_team_channels_removed",
        scope=scope_kind,
        scope_id=scope_id,
        auto=auto,
        removed=job.done,
        pending=job.failed,
        **_LOG,
    )
    return job.finish()


def run_cleanup(
    *,
    client: TeamChannelsClient = internal_client,
    api: DiscordApi = discord_api,
) -> JobUpdate | None:
    listing = client.fetch_due_cleanup()
    if listing is None:
        log.warning("dsm_cleanup_listing_unavailable", **_LOG)
        return None
    job = _Job(
        None,
        client,
        api,
        lease_id=listing.lease_id,
        epochs=listing.epochs,
        total=len(listing.records),
    )
    try:
        _remove_records(
            job,
            listing.records,
            manual=False,
            members_by_record=listing.members,
            managed_by_guild={
                g: set(ids) for g, ids in listing.managed_category_ids.items()
            },
            excluded_by_guild={
                g: set(ids) for g, ids in listing.excluded_channel_ids.items()
            },
            approved_by_guild={
                g: set(ids) for g, ids in listing.approved_private_channel_ids.items()
            },
        )
    finally:
        if listing.lease_id:
            client.release_cleanup(listing.lease_id)
    log.info(
        "dsm_cleanup_finished",
        records=len(listing.records),
        removed=job.done,
        pending=job.failed,
        **_LOG,
    )
    return job.finish()


@shared_task(ignore_result=True, soft_time_limit=240, time_limit=300)
def create_team_channels(
    job_id: str,
    scope_kind: str,
    scope_id: int,
    category_id: str,
    claim_ids: list[int],
    create_lobby: bool,
) -> None:
    if _is_test_environment():
        return
    run_create(job_id, scope_kind, scope_id, category_id, claim_ids, create_lobby)


@shared_task(ignore_result=True, soft_time_limit=240, time_limit=300)
def remove_team_channels(
    job_id: str | None,
    scope_kind: str,
    scope_id: int,
    auto: bool = False,
    record_ids: list[int] | None = None,
) -> None:
    if _is_test_environment():
        return
    run_remove(job_id, scope_kind, scope_id, auto, record_ids)


@shared_task(ignore_result=True, soft_time_limit=240, time_limit=300)
def cleanup_due_team_channels() -> None:
    if _is_test_environment():
        return
    run_cleanup()
