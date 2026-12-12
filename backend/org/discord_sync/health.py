from datetime import datetime, timedelta

from discordbot.membership_limits import REPAIR_INTERVAL_S
from discordbot.models import DiscordMembershipSource
from org.discord_sync.sources import is_live
from org.models import OrgDiscordMembershipSync


def derive(
    sync: OrgDiscordMembershipSync,
    source: DiscordMembershipSource | None,
    now: datetime,
) -> tuple[str, str | None]:
    if not sync.enabled:
        return "disabled", None
    stale_before = now - timedelta(seconds=2 * REPAIR_INTERVAL_S)
    if (
        sync.state == "pending"
        and sync.last_attempt_at is None
        and (sync.next_reconcile_at is None or sync.next_reconcile_at >= stale_before)
    ):
        return "pending", None
    if source is None or not is_live(source, now):
        return "degraded", "source_stale"
    if sync.last_attempt_at is None or sync.last_attempt_at < stale_before:
        return "degraded", "worker_stale"
    if sync.reason:
        return (
            "blocked"
            if sync.reason
            in {"bot_unavailable", "members_intent_required", "missing_access"}
            else "degraded"
        ), sync.reason
    if sync.current_run_id:
        return "syncing", None
    if sync.last_success_at is not None and sync.last_success_at >= stale_before:
        return "healthy", None
    return "degraded", "repair_incomplete"
