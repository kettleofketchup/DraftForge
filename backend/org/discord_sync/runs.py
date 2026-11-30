import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import islice
from typing import Literal
from uuid import UUID

from django.db.models import Q
from django.utils import timezone
from pydantic import TypeAdapter, ValidationError

from app.models import CustomUser
from discordbot import membership_limits as limits
from discordbot.membership_fetch import roster_digest
from discordbot.membership_schemas import DiscordMemberPayload, Snowflake
from discordbot.models import DiscordMembershipSource
from org.discord_sync import candidates
from org.discord_sync.fence import membership_fence
from org.discord_sync.lifecycle import activate_membership
from org.discord_sync.sources import TERMINAL_RUN_STATES, is_live
from org.models import (
    Organization,
    OrgDiscordMembershipCheck,
    OrgDiscordMembershipRun,
    OrgDiscordMembershipRunPage,
    OrgDiscordMembershipSync,
    OrgLog,
    OrgUser,
)
from telemetry.logging import get_logger
from user.discord_identity import resolve_discord_member

log = get_logger(__name__)
snowflake = TypeAdapter(Snowflake)


@dataclass(frozen=True)
class RunHandle:
    run_id: UUID
    lease_token: str
    org_id: int
    guild_id: str
    generation: int
    source_epoch: UUID
    source_revision: int
    expires_at: datetime
    phase: str
    phase_cursor: int
    lease_expires_at: datetime


@dataclass(frozen=True)
class RunProgress:
    phase: str
    phase_cursor: int
    complete: bool


@dataclass(frozen=True)
class SweepResult:
    expired: int
    degraded: int
    pages_deleted: int
    checks_requeued: int


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _lease_matches(run: OrgDiscordMembershipRun, token: str, now: datetime) -> bool:
    return bool(
        run.state not in TERMINAL_RUN_STATES
        and run.lease_token_hash
        and secrets.compare_digest(run.lease_token_hash, token_hash(token))
        and run.lease_expires_at > now
        and run.expires_at > now
    )


def _renew(run: OrgDiscordMembershipRun, now: datetime) -> None:
    run.lease_expires_at = min(
        now + timedelta(seconds=limits.RUN_LEASE_S), run.expires_at
    )


def _handle(run: OrgDiscordMembershipRun, token: str) -> RunHandle:
    return RunHandle(
        run.pk,
        token,
        run.organization_id,
        run.guild_id,
        run.generation,
        run.source_epoch,
        run.source_revision,
        run.expires_at,
        run.state,
        run.phase_cursor,
        run.lease_expires_at,
    )


def valid_fences(
    sync: OrgDiscordMembershipSync,
    source: DiscordMembershipSource | None,
    *,
    generation: int,
    guild_id: str,
    epoch: UUID | None,
    revision: int | None,
    now: datetime,
) -> bool:
    return bool(
        sync.enabled
        and sync.generation == generation
        and sync.guild_id == guild_id
        and Organization.objects.nocache()
        .filter(pk=sync.organization_id, discord_server_id=guild_id)
        .exists()
        and source is not None
        and is_live(source, now)
        and source.epoch == epoch
        and source.observation_revision == revision
    )


def _valid_run(
    sync: OrgDiscordMembershipSync, run: OrgDiscordMembershipRun, now: datetime
) -> bool:
    source = (
        DiscordMembershipSource.objects.nocache().filter(guild_id=run.guild_id).first()
    )
    return bool(
        sync.current_run_id == run.pk
        and run.expires_at > now
        and run.state not in TERMINAL_RUN_STATES
        and valid_fences(
            sync,
            source,
            generation=run.generation,
            guild_id=run.guild_id,
            epoch=run.source_epoch,
            revision=run.source_revision,
            now=now,
        )
    )


def _end(
    sync: OrgDiscordMembershipSync,
    run: OrgDiscordMembershipRun,
    state: str,
    now: datetime,
    *,
    reason: str = "",
) -> None:
    run.state = state
    run.completed_at = now
    run.error_code = reason
    run.lease_token_hash = ""
    run.save()
    OrgDiscordMembershipCheck.objects.filter(
        run=run, state__in=["pending", "claimed", "failed"]
    ).update(state="stale", token_hash="")
    if sync.current_run_id == run.pk:
        sync.current_run_id = None
        sync.next_reconcile_at = now
        sync.save(update_fields=["current_run", "next_reconcile_at", "updated_at"])


def mark_failure(sync: OrgDiscordMembershipSync, reason: str, now: datetime) -> None:
    state = (
        "blocked"
        if reason in {"bot_unavailable", "members_intent_required", "missing_access"}
        else "degraded"
    )
    if sync.state != state:
        OrgLog.objects.create(
            organization_id=sync.organization_id,
            actor=None,
            action="discord_sync_failed",
            details={"generation": sync.generation, "reason": reason},
        )
        log.warning(
            "membership_sync_failed",
            system="discord",
            subsystem="members",
            org_id=sync.organization_id,
            guild_id=sync.guild_id,
            generation=sync.generation,
            reason=reason,
        )
    delay = min(
        limits.RETRY_INITIAL_S * 2 ** min(sync.failure_count, 5), limits.RETRY_MAX_S
    )
    sync.failure_count += 1
    sync.state = state
    sync.reason = reason
    sync.next_reconcile_at = now + timedelta(seconds=delay)
    sync.save(
        update_fields=[
            "failure_count",
            "state",
            "reason",
            "next_reconcile_at",
            "updated_at",
        ]
    )


def claim_due(
    limit: int = 10, *, now: datetime, guild_id: str | None = None
) -> list[RunHandle]:
    eligible = (
        OrgDiscordMembershipSync.objects.nocache()
        .filter(enabled=True)
        .filter(Q(current_run__isnull=False) | Q(next_reconcile_at__lte=now))
    )
    if guild_id is not None:
        eligible = eligible.filter(guild_id=guild_id)
    rows = list(
        eligible.order_by("organization_id").values_list(
            "organization_id", "guild_id", "current_run_id"
        )
    )
    rows.sort(key=lambda row: row[2] is None)
    handles: list[RunHandle] = []
    selected = guild_id
    for org_id, guild, _ in rows:
        if len(handles) >= min(limit, limits.DISPATCH_BATCH):
            break
        if selected is not None and selected != guild:
            continue
        with membership_fence(org_id, guild_id=guild) as sync:
            if not sync.enabled or sync.guild_id != guild:
                continue
            run = (
                OrgDiscordMembershipRun.objects.nocache()
                .filter(pk=sync.current_run_id)
                .first()
            )
            if run is not None:
                if not _valid_run(sync, run, now):
                    _end(
                        sync, run, "expired" if run.expires_at <= now else "stale", now
                    )
                    run = None
                elif run.lease_token_hash and run.lease_expires_at > now:
                    continue
            source = (
                DiscordMembershipSource.objects.nocache().filter(guild_id=guild).first()
            )
            if source is None or not valid_fences(
                sync,
                source,
                generation=sync.generation,
                guild_id=guild,
                epoch=source.epoch,
                revision=source.observation_revision,
                now=now,
            ):
                continue
            token = secrets.token_urlsafe(32)
            if run is not None:
                OrgDiscordMembershipCheck.objects.filter(
                    run=run, state="claimed"
                ).update(
                    state="pending",
                    token_hash="",
                    source_epoch=None,
                    baseline_revision=None,
                    claimed_at=None,
                    claimed_until=None,
                )
                if run.state in {"claimed", "staging"}:
                    run.pages.all().delete()
                    run.state = "claimed"
                    run.phase_cursor = 0
                run.lease_token_hash = token_hash(token)
                _renew(run, now)
                run.save()
            else:
                if sync.next_reconcile_at is None or sync.next_reconcile_at > now:
                    continue
                run = OrgDiscordMembershipRun.objects.create(
                    organization_id=org_id,
                    guild_id=guild,
                    generation=sync.generation,
                    source_epoch=source.epoch,
                    source_revision=source.observation_revision,
                    lease_token_hash=token_hash(token),
                    lease_expires_at=now + timedelta(seconds=limits.RUN_LEASE_S),
                    expires_at=now + timedelta(seconds=limits.RUN_EXPIRY_S),
                )
                sync.current_run = run
                sync.last_attempt_at = now
                if not sync.reason:
                    sync.state = "syncing"
                sync.save(
                    update_fields=[
                        "current_run",
                        "last_attempt_at",
                        "state",
                        "updated_at",
                    ]
                )
            selected = guild
            handles.append(_handle(run, token))
    return handles


def renew(run_id: UUID, *, lease_token: str, now: datetime) -> datetime | None:
    row = OrgDiscordMembershipRun.objects.nocache().filter(pk=run_id).first()
    if row is None:
        return None
    with membership_fence(row.organization_id, guild_id=row.guild_id) as sync:
        run = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
        if not _lease_matches(run, lease_token, now) or not _valid_run(sync, run, now):
            return None
        _renew(run, now)
        run.save(update_fields=["lease_expires_at"])
        return run.lease_expires_at


def release(run_id: UUID, *, lease_token: str) -> bool:
    row = OrgDiscordMembershipRun.objects.nocache().filter(pk=run_id).first()
    if row is None:
        return False
    with membership_fence(row.organization_id, guild_id=row.guild_id):
        run = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
        if not _lease_matches(run, lease_token, timezone.now()):
            return False
        run.lease_token_hash = ""
        run.save(update_fields=["lease_token_hash"])
        return True


def stage_page(
    run_id: UUID,
    *,
    lease_token: str,
    page_index: int,
    members: list[DiscordMemberPayload],
) -> Literal["stored", "identical", "aborted"]:
    row = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
    with membership_fence(row.organization_id, guild_id=row.guild_id) as sync:
        run = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
        now = timezone.now()
        if not _lease_matches(run, lease_token, now):
            return "aborted"
        if not _valid_run(sync, run, now):
            _end(sync, run, "stale", now)
            return "aborted"
        if run.state not in {"claimed", "staging"}:
            return "aborted"
        if len(members) > limits.UPLOAD_PAGE_SIZE or not 0 <= page_index < (
            limits.MAX_RAW_MEMBERS // limits.UPLOAD_PAGE_SIZE
        ):
            _end(sync, run, "failed", now, reason="invalid_roster")
            mark_failure(sync, "invalid_roster", now)
            return "aborted"
        data = [member.model_dump() for member in members]
        digest = hashlib.sha256(repr(data).encode()).hexdigest()
        existing = run.pages.filter(page_index=page_index).first()
        if existing is not None and existing.digest != digest:
            _end(sync, run, "failed", now, reason="invalid_roster")
            mark_failure(sync, "invalid_roster", now)
            return "aborted"
        if existing is None:
            OrgDiscordMembershipRunPage.objects.create(
                run=run, page_index=page_index, members=data, digest=digest
            )
        run.state = "staging"
        _renew(run, now)
        run.save(update_fields=["state", "lease_expires_at"])
        return "identical" if existing else "stored"


def _members(run: OrgDiscordMembershipRun) -> list[DiscordMemberPayload]:
    return [
        DiscordMemberPayload.model_validate(member)
        for page in run.pages.order_by("page_index").iterator(chunk_size=100)
        for member in page.members
    ]


def finalize(
    run_id: UUID,
    *,
    lease_token: str,
    page_count: int,
    raw_count: int,
    human_count: int,
    digest: str,
    bot_id: str,
) -> Literal["ready", "stale", "invalid"]:
    row = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
    with membership_fence(row.organization_id, guild_id=row.guild_id) as sync:
        run = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
        now = timezone.now()
        if not _lease_matches(run, lease_token, now):
            return "stale"
        if not _valid_run(sync, run, now):
            _end(sync, run, "stale", now)
            return "stale"
        if run.state not in {"claimed", "staging"}:
            return "invalid"
        members = _members(run)
        humans = [member for member in members if not member.bot]
        try:
            snowflake.validate_python(bot_id)
            valid_bot = all(
                member.bot for member in members if member.discord_id == bot_id
            )
        except ValidationError:
            valid_bot = False
        indices = list(
            run.pages.order_by("page_index").values_list("page_index", flat=True)
        )
        if not (
            valid_bot
            and 0 <= page_count <= limits.MAX_RAW_MEMBERS // limits.UPLOAD_PAGE_SIZE
            and indices == list(range(page_count))
            and human_count == len(humans)
            and max(len(members), human_count + 1)
            <= raw_count
            <= limits.MAX_RAW_MEMBERS
            and len({member.discord_id for member in members}) == len(members)
            and roster_digest(humans) == digest
        ):
            _end(sync, run, "failed", now, reason="invalid_roster")
            mark_failure(sync, "invalid_roster", now)
            return "invalid"
        run.expected_pages = page_count
        run.raw_count = raw_count
        run.human_count = human_count
        run.digest = digest
        run.state = "ready"
        _renew(run, now)
        run.save()
        return "ready"


def _locked_identity(org_id: int, user_id: int, discord_id: str) -> CustomUser | None:
    member = (
        OrgUser.objects.nocache()
        .select_for_update()
        .filter(organization_id=org_id, user_id=user_id)
        .first()
    )
    user = CustomUser.objects.nocache().select_for_update().filter(pk=user_id).first()
    if (
        member is None
        and OrgUser.objects.nocache()
        .filter(organization_id=org_id, user_id=user_id)
        .exists()
    ):
        return None
    return user if user is not None and user.discordId == discord_id else None


def advance(run_id: UUID, *, lease_token: str) -> RunProgress:
    row = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
    batch: list[tuple[DiscordMemberPayload, int]] = []
    if row.state in {"ready", "applying"} and _lease_matches(
        row, lease_token, timezone.now()
    ):
        humans = [member for member in _members(row) if not member.bot]
        for member in humans[row.phase_cursor : row.phase_cursor + 100]:
            user, _ = resolve_discord_member(member)
            batch.append((member, user.pk))
    with membership_fence(row.organization_id, guild_id=row.guild_id) as sync:
        run = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
        now = timezone.now()
        if not _lease_matches(run, lease_token, now):
            return RunProgress(run.state, run.phase_cursor, False)
        if not _valid_run(sync, run, now):
            _end(sync, run, "stale", now)
            return RunProgress("stale", run.phase_cursor, False)
        if run.phase_cursor != row.phase_cursor or run.state != row.state:
            return RunProgress(run.state, run.phase_cursor, False)
        if run.state in {"ready", "applying"}:
            run.state = "applying"
            org = Organization.objects.nocache().get(pk=run.organization_id)
            for member, user_id in batch:
                user = _locked_identity(org.pk, user_id, member.discord_id)
                if user is not None:
                    _, transition = activate_membership(
                        org, user, origin="run", nickname=member.nick, run_id=run.pk
                    )
                    if transition in run.summary:
                        run.summary[transition] += 1
                run.phase_cursor += 1
            if not batch:
                candidate_batch = list(islice(candidates.for_run(run), 100))
                for user in candidate_batch:
                    OrgDiscordMembershipCheck.objects.get_or_create(
                        run=run,
                        discord_id=user.discordId,
                        origin="run",
                        defaults={
                            "organization_id": org.pk,
                            "user": user,
                            "generation": run.generation,
                        },
                    )
                if len(candidate_batch) < 100:
                    run.summary["unlinked_unchanged"] = (
                        OrgUser.objects.nocache()
                        .active()
                        .filter(organization_id=org.pk)
                        .filter(Q(user__discordId__isnull=True) | Q(user__discordId=""))
                        .count()
                    )
                    run.state = "checking"
        _renew(run, now)
        run.save()
        complete = (
            run.state == "checking" and not run.checks.exclude(state="done").exists()
        )
        return RunProgress(run.state, run.phase_cursor, complete)


def finish(run_id: UUID, *, lease_token: str) -> None:
    row = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
    with membership_fence(row.organization_id, guild_id=row.guild_id) as sync:
        run = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
        now = timezone.now()
        if not _lease_matches(run, lease_token, now):
            return
        if not _valid_run(sync, run, now):
            _end(sync, run, "stale", now)
            return
        if run.state != "checking" or run.checks.exclude(state="done").exists():
            return
        _end(sync, run, "completed", now)
        sync.last_summary = run.summary
        sync.last_success_at = now
        sync.failure_count = 0
        sync.state = "healthy"
        sync.reason = None
        sync.next_reconcile_at = now + timedelta(
            seconds=limits.REPAIR_INTERVAL_S
            + secrets.randbelow(limits.REPAIR_JITTER_S + 1)
        )
        sync.save()


def fail(run_id: UUID, *, lease_token: str, error_code: str) -> None:
    row = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
    with membership_fence(row.organization_id, guild_id=row.guild_id) as sync:
        run = OrgDiscordMembershipRun.objects.nocache().get(pk=run_id)
        now = timezone.now()
        if not _lease_matches(run, lease_token, now):
            return
        if not _valid_run(sync, run, now):
            _end(sync, run, "stale", now)
            return
        _end(sync, run, "failed", now, reason=error_code)
        mark_failure(sync, error_code, now)


def sweep(now: datetime) -> SweepResult:
    expired = degraded = requeued = 0
    for row in (
        OrgDiscordMembershipRun.objects.nocache()
        .filter(expires_at__lte=now)
        .exclude(state__in=TERMINAL_RUN_STATES)
        .iterator(chunk_size=100)
    ):
        with membership_fence(row.organization_id, guild_id=row.guild_id) as sync:
            run = OrgDiscordMembershipRun.objects.nocache().get(pk=row.pk)
            if run.state not in TERMINAL_RUN_STATES and run.expires_at <= now:
                _end(sync, run, "expired", now)
                expired += 1
    for row in (
        OrgDiscordMembershipSync.objects.nocache()
        .filter(enabled=True)
        .iterator(chunk_size=100)
    ):
        with membership_fence(row.organization_id, guild_id=row.guild_id) as sync:
            source = (
                DiscordMembershipSource.objects.nocache()
                .filter(guild_id=sync.guild_id)
                .first()
            )
            if (
                sync.enabled
                and (source is None or not is_live(source, now))
                and sync.reason != "source_stale"
            ):
                mark_failure(sync, "source_stale", now)
                degraded += 1
    due = OrgDiscordMembershipCheck.objects.filter(
        Q(state="claimed", claimed_until__lte=now)
        | Q(state="failed", next_attempt_at__lte=now)
        | Q(state="stale")
    )
    for row in due.iterator(chunk_size=100):
        with membership_fence(row.organization_id) as sync:
            check = OrgDiscordMembershipCheck.objects.get(pk=row.pk)
            if check.state not in {"claimed", "failed", "stale"}:
                continue
            if not sync.enabled or sync.generation != check.generation:
                continue
            if check.run_id:
                run = OrgDiscordMembershipRun.objects.nocache().get(pk=check.run_id)
                if run.state in TERMINAL_RUN_STATES or sync.current_run_id != run.pk:
                    continue
            duplicate = OrgDiscordMembershipCheck.objects.filter(
                organization_id=row.organization_id,
                discord_id=row.discord_id,
                origin=row.origin,
                state="pending",
            ).exists()
            if duplicate:
                check.state = "done"
                check.token_hash = ""
                check.save(update_fields=["state", "token_hash"])
                continue
            previous_state = check.state
            check.state = "pending"
            check.token_hash = ""
            check.source_epoch = None
            check.baseline_revision = None
            check.claimed_at = check.claimed_until = None
            check.next_attempt_at = (
                now
                if previous_state == "failed"
                else now
                + timedelta(
                    seconds=min(
                        limits.RETRY_INITIAL_S * 2 ** min(check.attempts, 5),
                        limits.RETRY_MAX_S,
                    )
                )
            )
            if previous_state != "failed":
                check.attempts += 1
            check.save()
            requeued += 1
    cutoff = now - timedelta(seconds=limits.STAGING_RETENTION_S)
    old = OrgDiscordMembershipRun.objects.filter(state__in=TERMINAL_RUN_STATES).filter(
        Q(completed_at__lte=cutoff)
        | Q(completed_at__isnull=True, expires_at__lte=cutoff)
    )
    pages_deleted, _ = OrgDiscordMembershipRunPage.objects.filter(run__in=old).delete()
    return SweepResult(expired, degraded, pages_deleted, requeued)
