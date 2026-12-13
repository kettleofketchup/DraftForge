import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from django.db.models import Q
from pydantic import ValidationError

from app.models import CustomUser
from discordbot import membership_limits as limits
from discordbot.membership_fetch import AccessProof
from discordbot.membership_schemas import DiscordMemberPayload
from discordbot.models import DiscordMembershipSource
from org.discord_sync import runs
from org.discord_sync.fence import membership_fence
from org.discord_sync.lifecycle import activate_membership, deactivate_membership
from org.discord_sync.sources import is_live
from org.models import (
    Organization,
    OrgDiscordMembershipCheck,
    OrgDiscordMembershipRun,
    OrgDiscordMembershipSync,
)
from user.discord_identity import resolve_discord_member


@dataclass(frozen=True)
class CheckHandle:
    token: str
    discord_id: str
    guild_id: str
    claimed_at: datetime
    baseline_revision: int
    expires_at: datetime


@dataclass(frozen=True)
class CheckResult:
    token: str
    state: Literal["present", "absent", "unavailable"]
    member: DiscordMemberPayload | None = None
    reason: str | None = None
    access_proof: AccessProof | None = None


@dataclass
class ApplyCounts:
    applied: int = 0
    unchanged: int = 0
    protected: int = 0
    stale: int = 0
    failed: int = 0


def claim(
    *,
    scope: Literal["run", "pending"],
    run_id: UUID | None,
    limit: int = 25,
    now: datetime,
) -> list[CheckHandle]:
    if scope not in {"run", "pending"} or (scope == "run" and run_id is None):
        raise ValueError("A run scope requires a run id")
    query = (
        OrgDiscordMembershipCheck.objects.nocache()
        .filter(state="pending")
        .filter(Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=now))
    )
    query = (
        query.filter(run_id=run_id, origin="run")
        if scope == "run"
        else query.exclude(origin="run")
    )
    handles: list[CheckHandle] = []
    for row in query.order_by("created_at").iterator(chunk_size=100):
        if len(handles) >= min(limit, limits.CHECK_BATCH):
            break
        guild = (
            OrgDiscordMembershipSync.objects.nocache()
            .filter(organization_id=row.organization_id)
            .values_list("guild_id", flat=True)
            .first()
        )
        if not guild:
            continue
        with membership_fence(row.organization_id, guild_id=guild) as sync:
            check = OrgDiscordMembershipCheck.objects.nocache().get(pk=row.pk)
            if check.state != "pending" or (
                check.next_attempt_at and check.next_attempt_at > now
            ):
                continue
            source = (
                DiscordMembershipSource.objects.nocache().filter(guild_id=guild).first()
            )
            if source is None or not is_live(source, now):
                continue
            if not runs.valid_fences(
                sync,
                source,
                generation=check.generation,
                guild_id=guild,
                epoch=source.epoch,
                revision=source.observation_revision,
                now=now,
            ):
                check.state = "stale"
                check.save(update_fields=["state"])
                continue
            if check.run_id:
                run = OrgDiscordMembershipRun.objects.nocache().get(pk=check.run_id)
                if not runs._valid_run(sync, run, now):
                    runs._end(sync, run, "stale", now)
                    continue
                if (
                    run.state != "checking"
                    or not run.lease_token_hash
                    or run.lease_expires_at <= now
                ):
                    continue
            token = secrets.token_urlsafe(32)
            check.state = "claimed"
            check.token_hash = runs.token_hash(token)
            check.source_epoch = source.epoch
            check.baseline_revision = source.observation_revision
            check.claimed_at = now
            check.claimed_until = now + timedelta(seconds=limits.CHECK_RESULT_WINDOW_S)
            check.save()
            handles.append(
                CheckHandle(
                    token,
                    check.discord_id,
                    guild,
                    now,
                    check.baseline_revision,
                    check.claimed_until,
                )
            )
    return handles


def _valid_proof(
    check: OrgDiscordMembershipCheck,
    proof: AccessProof | None,
    guild_id: str,
    now: datetime,
) -> bool:
    if not isinstance(proof, AccessProof) or proof.guild_id != guild_id:
        return False
    try:
        runs.snowflake.validate_python(proof.bot_id)
    except ValidationError:
        return False
    checked_at = proof.checked_at
    return bool(
        isinstance(checked_at, datetime)
        and checked_at.tzinfo is not None
        and checked_at.utcoffset() == timedelta(0)
        and check.claimed_at is not None
        and check.claimed_at <= checked_at <= now
        and now - checked_at <= timedelta(seconds=limits.CHECK_RESULT_WINDOW_S)
    )


def _stale(check: OrgDiscordMembershipCheck) -> str:
    if check.state == "claimed":
        check.state = "stale"
        check.save(update_fields=["state"])
    return "stale"


def _apply(result: CheckResult, now: datetime) -> str:
    row = (
        OrgDiscordMembershipCheck.objects.nocache()
        .filter(token_hash=runs.token_hash(result.token))
        .first()
    )
    if row is None:
        return "stale"
    resolved_id = row.user_id
    if result.state == "present":
        if (
            result.member is None
            or result.member.bot
            or result.member.discord_id != row.discord_id
        ):
            return "stale"
        if row.state == "claimed" and resolved_id is None:
            resolved, _ = resolve_discord_member(result.member)
            resolved_id = resolved.pk
    guild = (
        OrgDiscordMembershipSync.objects.nocache()
        .filter(organization_id=row.organization_id)
        .values_list("guild_id", flat=True)
        .first()
    )
    if not guild:
        return "stale"
    with membership_fence(row.organization_id, guild_id=guild) as sync:
        check = OrgDiscordMembershipCheck.objects.nocache().get(pk=row.pk)
        if check.token_hash != runs.token_hash(result.token):
            return "stale"
        if check.state in {"done", "failed"}:
            return "unchanged"
        source = (
            DiscordMembershipSource.objects.nocache().filter(guild_id=guild).first()
        )
        if (
            check.state != "claimed"
            or check.claimed_until is None
            or check.claimed_until <= now
            or not runs.valid_fences(
                sync,
                source,
                generation=check.generation,
                guild_id=guild,
                epoch=check.source_epoch,
                revision=check.baseline_revision,
                now=now,
            )
        ):
            return _stale(check)
        run = (
            OrgDiscordMembershipRun.objects.nocache().filter(pk=check.run_id).first()
            if check.run_id
            else None
        )
        if check.run_id and (
            run is None
            or not runs._valid_run(sync, run, now)
            or run.guild_id != guild
            or not run.lease_token_hash
            or run.lease_expires_at <= now
        ):
            return _stale(check)
        if result.state == "absent" and not _valid_proof(
            check, result.access_proof, guild, now
        ):
            return _stale(check)
        if result.state not in {"absent", "present", "unavailable"}:
            return _stale(check)
        if result.state == "unavailable":
            if run is not None and check.attempts == 0:
                run.summary["failed"] += 1
                run.save(update_fields=["summary"])
            check.state = "failed"
            check.next_attempt_at = now + timedelta(
                seconds=min(
                    limits.RETRY_INITIAL_S * 2 ** min(check.attempts, 5),
                    limits.RETRY_MAX_S,
                )
            )
            check.attempts += 1
            check.save()
            runs.mark_failure(sync, result.reason or "fetch_failed", now)
            return "failed"
        if resolved_id is None:
            resolved_id = (
                CustomUser.objects.nocache()
                .filter(discordId=check.discord_id)
                .values_list("pk", flat=True)
                .first()
            )
        user = (
            runs._locked_identity(sync.organization_id, resolved_id, check.discord_id)
            if resolved_id is not None
            else None
        )
        if user is None:
            if resolved_id is not None:
                return _stale(check)
            transition = "unchanged"
        else:
            org = Organization.objects.nocache().get(pk=sync.organization_id)
            if result.state == "present":
                _, transition = activate_membership(
                    org,
                    user,
                    origin=check.origin,
                    nickname=result.member.nick,
                    run_id=check.run_id,
                )
            else:
                transition = deactivate_membership(
                    org, user, run_id=check.run_id, generation=check.generation
                )
            check.user_id = user.pk
        check.state = "done"
        check.save(update_fields=["state", "user"])
        key = "deactivated" if transition == "tombstoned" else transition
        if run is not None and key in run.summary:
            run.summary[key] += 1
            run.save(update_fields=["summary"])
        if transition in {"unchanged", "protected"}:
            return transition
        return "applied"


def apply_results(results: list[CheckResult], *, now: datetime) -> ApplyCounts:
    counts = ApplyCounts()
    for result in results:
        outcome = _apply(result, now)
        setattr(counts, outcome, getattr(counts, outcome) + 1)
    return counts
