from datetime import datetime, timedelta

from discordbot import membership_limits as limits
from org.models import OrgDiscordMembershipSync, OrgLog
from telemetry.logging import get_logger

log = get_logger(__name__)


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
