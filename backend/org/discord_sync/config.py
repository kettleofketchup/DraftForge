from collections.abc import Callable

from django.utils import timezone
from rest_framework.exceptions import APIException

from app.models import CustomUser
from discordbot.membership_limits import MANUAL_RECONCILE_COOLDOWN_S
from org.discord_sync.fence import membership_fence, require_membership_fence
from org.models import (
    Organization,
    OrgDiscordMembershipCheck,
    OrgDiscordMembershipRun,
    OrgDiscordMembershipSync,
    OrgLog,
)
from org.models_discord_sync import default_summary
from telemetry.logging import get_logger

log = get_logger(__name__)

CONFIG_FIELDS = [
    "enabled",
    "generation",
    "guild_id",
    "state",
    "reason",
    "next_reconcile_at",
    "current_run",
    "last_manual_reconcile_at",
    "last_attempt_at",
    "last_success_at",
    "last_summary",
    "updated_at",
]


class ConfigConflict(APIException):
    status_code = 409
    default_detail = {
        "code": "configuration_changed",
        "error": "Configuration changed; refresh and try again.",
    }


class GuildRequired(APIException):
    status_code = 400
    default_detail = {"code": "guild_required", "error": "Link a Discord server first."}


class ReconcileCooldown(APIException):
    status_code = 429
    default_detail = {
        "code": "cooldown",
        "error": "Wait before requesting another reconciliation.",
    }


def stale_work(sync: OrgDiscordMembershipSync) -> None:
    require_membership_fence(sync.organization_id)
    OrgDiscordMembershipRun.objects.filter(
        organization_id=sync.organization_id
    ).exclude(state__in=["completed", "failed", "stale", "expired"]).update(
        state="stale"
    )
    OrgDiscordMembershipCheck.objects.filter(
        organization_id=sync.organization_id, state__in=["pending", "claimed"]
    ).update(state="stale")
    sync.current_run_id = None


def _bump_generation(sync: OrgDiscordMembershipSync) -> None:
    stale_work(sync)
    sync.generation += 1
    sync.reason = None
    sync.last_manual_reconcile_at = None
    sync.last_attempt_at = None
    sync.last_success_at = None
    sync.last_summary = default_summary()


def set_enabled(
    org: Organization, *, enabled: bool, expected_generation: int, actor: CustomUser
) -> OrgDiscordMembershipSync:
    with membership_fence(org.pk) as sync:
        if sync.generation != expected_generation:
            raise ConfigConflict()
        guild = (
            Organization.objects.nocache()
            .values_list("discord_server_id", flat=True)
            .get(pk=org.pk)
            or ""
        )
        if enabled and not guild:
            raise GuildRequired()
        _bump_generation(sync)
        sync.enabled = enabled
        sync.guild_id = guild
        sync.state = "pending" if enabled else "disabled"
        sync.next_reconcile_at = timezone.now() if enabled else None
        sync.save(update_fields=CONFIG_FIELDS)
        OrgLog.objects.create(
            organization=org,
            actor=actor,
            action="discord_sync_enabled" if enabled else "discord_sync_disabled",
            details={"generation": sync.generation},
        )
        log.info(
            "membership_sync_configured",
            system="discord",
            subsystem="members",
            org_id=org.pk,
            guild_id=guild,
            generation=sync.generation,
            enabled=enabled,
        )
        return sync


def _guild_changed(sync: OrgDiscordMembershipSync, guild_id: str) -> None:
    if sync.guild_id == guild_id:
        return
    _bump_generation(sync)
    sync.guild_id = guild_id
    if not guild_id:
        sync.enabled = False
    sync.state = "pending" if sync.enabled else "disabled"
    sync.next_reconcile_at = timezone.now() if sync.enabled else None
    sync.save(update_fields=CONFIG_FIELDS)
    log.info(
        "membership_sync_guild_changed",
        system="discord",
        subsystem="members",
        org_id=sync.organization_id,
        guild_id=guild_id,
        generation=sync.generation,
        enabled=sync.enabled,
    )


def on_guild_changed(org_id: int, new_guild_id: str | None) -> None:
    with membership_fence(org_id) as sync:
        _guild_changed(sync, new_guild_id or "")


def persist_linked_guild(org: Organization, *, save: Callable[[], None]) -> None:
    with membership_fence(org.pk) as sync:
        prior = (
            Organization.objects.nocache()
            .values_list("discord_server_id", flat=True)
            .get(pk=org.pk)
            or ""
        )
        if sync.generation == 0 and not sync.guild_id:
            sync.guild_id = prior
            sync.save(update_fields=["guild_id"])
        elif sync.guild_id != prior:
            _guild_changed(sync, prior)
        save()
        sync.refresh_from_db()
        _guild_changed(sync, org.discord_server_id or "")


def set_linked_guild(org: Organization, *, guild_id: str | None) -> None:
    org.discord_server_id = guild_id or None
    org.save(update_fields=["discord_server_id"])


def request_reconcile(
    org: Organization, *, expected_generation: int
) -> OrgDiscordMembershipSync:
    with membership_fence(org.pk) as sync:
        if sync.generation != expected_generation or not sync.enabled:
            raise ConfigConflict()
        now = timezone.now()
        if (
            sync.last_manual_reconcile_at is not None
            and (now - sync.last_manual_reconcile_at).total_seconds()
            < MANUAL_RECONCILE_COOLDOWN_S
        ):
            raise ReconcileCooldown()
        sync.last_manual_reconcile_at = now
        sync.next_reconcile_at = now
        sync.save(
            update_fields=[
                "last_manual_reconcile_at",
                "next_reconcile_at",
                "updated_at",
            ]
        )
        return sync
