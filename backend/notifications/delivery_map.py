"""Message key -> DM kind, and ledger outcome -> delivery status. No database access."""

from discordbot.models import DMKind, DMStatus
from notifications.models.delivery import DeliveryStatus
from notifications.registry import MessageKey

DM_KIND_BY_KEY: dict[MessageKey, DMKind] = {
    MessageKey.SERIES_SIGNUP_REMINDER: DMKind.SIGNUP_REMINDER,
    MessageKey.EVENT_PROFILE_REMINDER: DMKind.PROFILE_REMINDER,
    MessageKey.TOURNAMENT_DRAFT_LINK: DMKind.TOURNAMENT_DRAFT_LINK,
    MessageKey.TOURNAMENT_HERODRAFT_LINK: DMKind.TOURNAMENT_HERODRAFT_LINK,
    MessageKey.LOBBY_INFO: DMKind.LOBBY_INFO,
    MessageKey.RSVP_SIGNUP_RECEIPT: DMKind.SIGNUP_CONFIRMATION,
    MessageKey.RSVP_REACHABILITY_CHECK: DMKind.SIGNUP_CONFIRMATION,
    MessageKey.SEASON_TEAM_APPROVED: DMKind.SEASON_NOTICE,
    MessageKey.SEASON_TEAM_REJECTED: DMKind.SEASON_NOTICE,
    MessageKey.SEASON_RESULT_REVIEW: DMKind.SEASON_NOTICE,
    MessageKey.SEASON_RESCHEDULE_PROPOSED: DMKind.SEASON_NOTICE,
    MessageKey.SEASON_RESCHEDULE_DECLINED: DMKind.SEASON_NOTICE,
    MessageKey.SEASON_MATCH_TIME_CHANGED: DMKind.SEASON_NOTICE,
    MessageKey.SEASON_ROSTER_ADDED: DMKind.SEASON_NOTICE,
    MessageKey.SEASON_ROSTER_REMOVED: DMKind.SEASON_NOTICE,
    MessageKey.SEASON_MATCH_REMINDER: DMKind.SEASON_NOTICE,
}

_BY_LEDGER_STATUS: dict[str, DeliveryStatus | None] = {
    DMStatus.SENT: DeliveryStatus.SENT,
    DMStatus.FAILED: DeliveryStatus.FAILED,
    DMStatus.UNKNOWN: DeliveryStatus.UNKNOWN,
    DMStatus.SKIPPED_TEST_MODE: DeliveryStatus.SKIPPED_TEST,
    DMStatus.SKIPPED_NO_DISCORD: DeliveryStatus.SKIPPED_NO_DISCORD,
    DMStatus.SKIPPED_DISABLED: DeliveryStatus.FAILED,
    DMStatus.PENDING: None,
}


def dm_kind_for(key: str) -> DMKind:
    try:
        return DM_KIND_BY_KEY[MessageKey(key)]
    except (KeyError, ValueError):
        raise ValueError(f"{key!r} has no DM kind") from None


def delivery_status_for(
    outcome: str,
    *,
    ledger_status: str | None = None,
    delivery_status: str = DeliveryStatus.PENDING,
) -> DeliveryStatus | None:
    """The status to record for a send outcome, or None to leave the row as it is.

    ``ledger_unavailable`` records nothing, so the row stays pending and a
    later plan of the same dedupe scope sends it again. ``duplicate`` mirrors
    the ledger row only while the delivery is still pending; a refused resend
    of a failed delivery keeps its stored error.
    """
    if outcome == "ledger_unavailable":
        return None
    if outcome == "duplicate":
        if delivery_status != DeliveryStatus.PENDING or ledger_status is None:
            return None
        return _BY_LEDGER_STATUS.get(ledger_status)
    return _BY_LEDGER_STATUS.get(outcome)
