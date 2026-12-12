import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from app.models import CustomUser
from discordbot.membership_limits import AVAILABILITY_LEASE_S, MAX_HINT_DELIVERIES
from discordbot.models import DiscordMembershipSource
from org.discord_sync.failures import mark_failure
from org.discord_sync.fence import membership_fence
from org.discord_sync.gates import request_member_check
from org.models import (
    Organization,
    OrgDiscordMembershipCheck,
    OrgDiscordMembershipRun,
    OrgDiscordMembershipSync,
)
from telemetry.logging import get_logger

log = get_logger(__name__)

TERMINAL_RUN_STATES = ("completed", "failed", "stale", "expired")


@dataclass(frozen=True)
class SourceClaim:
    epoch: UUID
    owner_token: str
    lease_expires_at: datetime


@dataclass(frozen=True)
class SourceConflict:
    code: str = "source_owned"


@dataclass(frozen=True)
class CheckHandle:
    check_id: UUID
    org_id: int
    generation: int


@dataclass(frozen=True)
class HintResult:
    revision: int
    checks: list[CheckHandle]


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def is_live(source: DiscordMembershipSource, now: datetime) -> bool:
    return bool(
        source.epoch
        and source.retired_at is None
        and source.available
        and source.available_until
        and source.available_until > now
        and source.owner_lease_expires_at
        and source.owner_lease_expires_at > now
    )


def _owner_matches(
    source: DiscordMembershipSource, epoch: UUID, token: str, now: datetime
) -> bool:
    return bool(
        source.epoch == epoch
        and source.retired_at is None
        and source.owner_lease_expires_at
        and source.owner_lease_expires_at > now
        and secrets.compare_digest(source.owner_token_hash, _hash(token))
    )


def _enabled_org_ids(guild_id: str) -> list[int]:
    return list(
        OrgDiscordMembershipSync.objects.nocache()
        .filter(guild_id=guild_id, enabled=True)
        .order_by("organization_id")
        .values_list("organization_id", flat=True)
    )


def _refresh_orgs(guild_id: str, now: datetime, retired_epoch: UUID | None) -> None:
    for org_id in _enabled_org_ids(guild_id):
        with membership_fence(org_id) as sync:
            if sync.guild_id != guild_id or not sync.enabled:
                continue
            if retired_epoch is not None:
                stale_runs = OrgDiscordMembershipRun.objects.filter(
                    organization_id=org_id, source_epoch=retired_epoch
                ).exclude(state__in=TERMINAL_RUN_STATES)
                if (
                    sync.current_run_id is not None
                    and stale_runs.filter(pk=sync.current_run_id).exists()
                ):
                    sync.current_run_id = None
                stale_runs.update(state="stale")
                OrgDiscordMembershipCheck.objects.filter(
                    organization_id=org_id,
                    source_epoch=retired_epoch,
                    state__in=["pending", "claimed"],
                ).update(state="stale")
            sync.next_reconcile_at = now
            sync.save(update_fields=["current_run", "next_reconcile_at", "updated_at"])


def _request_repair(guild_id: str, now: datetime) -> None:
    for org_id in _enabled_org_ids(guild_id):
        with membership_fence(org_id) as sync:
            if sync.guild_id != guild_id or not sync.enabled or sync.state == "blocked":
                continue
            mark_failure(sync, "repair_incomplete", now)
            sync.next_reconcile_at = now
            sync.save(update_fields=["next_reconcile_at", "updated_at"])


@transaction.atomic
def claim(
    guild_id: str, *, producer_label: str, current_owner_token: str | None
) -> SourceClaim | SourceConflict:
    source, _ = DiscordMembershipSource.objects.get_or_create(guild_id=guild_id)
    source = (
        DiscordMembershipSource.objects.nocache().select_for_update().get(pk=source.pk)
    )
    now = timezone.now()
    owned = (
        source.owner_lease_expires_at is not None
        and source.owner_lease_expires_at > now
    )
    if owned and not secrets.compare_digest(
        source.owner_token_hash, _hash(current_owner_token or "")
    ):
        log.warning(
            "membership_source_claim_rejected",
            system="discord",
            subsystem="members",
            guild_id=guild_id,
            epoch=str(source.epoch),
            revision=source.observation_revision,
            reason="source_owned",
        )
        return SourceConflict()
    token = secrets.token_urlsafe(32)
    previous = source.epoch
    source.epoch = uuid4()
    source.owner_token_hash = _hash(token)
    source.owner_lease_expires_at = now + timedelta(seconds=AVAILABILITY_LEASE_S)
    source.available = True
    source.available_until = source.owner_lease_expires_at
    source.retired_at = None
    source.producer_label = producer_label[:64]
    source.observation_revision += 1
    source.save()
    _refresh_orgs(guild_id, now, previous)
    log.info(
        "membership_source_claimed",
        system="discord",
        subsystem="members",
        guild_id=guild_id,
        epoch=str(source.epoch),
        revision=source.observation_revision,
        outcome="claimed",
    )
    return SourceClaim(source.epoch, token, source.owner_lease_expires_at)


@transaction.atomic
def heartbeat(
    guild_id: str,
    *,
    epoch: UUID,
    owner_token: str,
    available: bool,
    hints_dropped: bool = False,
) -> bool:
    source = (
        DiscordMembershipSource.objects.nocache()
        .select_for_update()
        .filter(guild_id=guild_id)
        .first()
    )
    now = timezone.now()
    if source is None or not _owner_matches(source, epoch, owner_token, now):
        log.warning(
            "membership_source_heartbeat_rejected",
            system="discord",
            subsystem="members",
            guild_id=guild_id,
            epoch=str(epoch),
            revision=source.observation_revision if source else 0,
            reason="source_missing" if source is None else "owner_stale_or_invalid",
        )
        return False
    source.available = available
    if available:
        source.available_until = now + timedelta(seconds=AVAILABILITY_LEASE_S)
        source.owner_lease_expires_at = source.available_until
        if hints_dropped:
            source.observation_revision += 1
    else:
        source.available_until = None
        source.retired_at = now
        source.observation_revision += 1
    source.save()
    if available and hints_dropped:
        _request_repair(guild_id, now)
        log.warning(
            "membership_source_hints_dropped",
            system="discord",
            subsystem="members",
            guild_id=guild_id,
            epoch=str(epoch),
            revision=source.observation_revision,
        )
    if not available:
        _refresh_orgs(guild_id, now, epoch)
        log.info(
            "membership_source_retired",
            system="discord",
            subsystem="members",
            guild_id=guild_id,
            epoch=str(epoch),
            revision=source.observation_revision,
            reason="unavailable",
        )
    return True


@transaction.atomic
def record_hint(
    guild_id: str, *, epoch: UUID, owner_token: str, discord_id: str, delivery_id: str
) -> HintResult:
    source = (
        DiscordMembershipSource.objects.nocache()
        .select_for_update()
        .filter(guild_id=guild_id)
        .first()
    )
    now = timezone.now()
    if (
        source is None
        or not _owner_matches(source, epoch, owner_token, now)
        or not is_live(source, now)
    ):
        log.warning(
            "membership_source_hint_rejected",
            system="discord",
            subsystem="members",
            guild_id=guild_id,
            epoch=str(epoch),
            revision=source.observation_revision if source else 0,
            reason="source_stale_or_invalid",
        )
        return HintResult(source.observation_revision if source else 0, [])
    key = f"discord_membership_hints:{guild_id}:{epoch}"
    deliveries: list[str] = cache.get(key, [])
    delivery = _hash(delivery_id)
    if delivery in deliveries:
        log.info(
            "membership_source_hint_duplicate",
            system="discord",
            subsystem="members",
            guild_id=guild_id,
            epoch=str(epoch),
            revision=source.observation_revision,
            outcome="duplicate",
        )
        return HintResult(source.observation_revision, [])
    source.observation_revision += 1
    source.save(update_fields=["observation_revision", "updated_at"])
    checks: list[CheckHandle] = []
    for org_id in _enabled_org_ids(guild_id):
        with membership_fence(org_id) as sync:
            if sync.guild_id != guild_id or not sync.enabled:
                continue
            user = CustomUser.objects.nocache().filter(discordId=discord_id).first()
            check = request_member_check(
                Organization(pk=org_id), user, origin="hint", discord_id=discord_id
            )
            checks.append(CheckHandle(check.id, org_id, sync.generation))
    recent = (deliveries + [delivery])[-MAX_HINT_DELIVERIES:]
    transaction.on_commit(lambda: cache.set(key, recent, timeout=AVAILABILITY_LEASE_S))
    return HintResult(source.observation_revision, checks)
