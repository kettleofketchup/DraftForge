from datetime import datetime, timedelta
from datetime import timezone as tz
from typing import TYPE_CHECKING, Any

import requests as req
from celery import Task, shared_task
from django.conf import settings

from common.internal_client import transport
from common.internal_client.transport import InternalAPIUnavailable
from discordbot.delivery_types import SendOutcome, SendResult
from discordbot.dm.keys import profile_reminder_key, signup_reminder_key
from discordbot.dm.send import DMOutcome
from discordbot.internal_client.discord_state import (
    check_message_log_exists,
    claim_discord_message_log_result,
    clear_event_signup_state,
    create_event_dm,
    create_event_log,
    create_message_log,
    finalize_discord_message_log,
    get_discord_event_state,
    get_first_message_log,
    get_or_create_discord_event,
    get_sync_discord_state,
    search_message_logs,
    update_discord_event,
    update_event_dm,
)
from discordbot.models import DMStatus, DMSubject, DMType
from discordbot.payloads import live_component_digest
from discordbot.utils import (
    DISCORD_API_BASE,
    MessageDeletedError,
    _get_headers,
    send_to_configured_channel,
    sync_edit_message,
    sync_send_embed_with_components_no_log,
)
from events.discord import (
    attendance_reminder_channel,
    build_attendance_reminder_embed,
    build_new_event_embed,
    build_profile_reminder_embed,
    build_signup_reminder_embed,
    new_event_channel,
    profile_reminder_channel,
    reminder_channel,
)
from events.discord.embeds import (
    build_announcement_v2,
    build_scheduled_event_payload,
    build_scheduled_event_sync_payload,
    build_subscriber_dm_v2,
)
from events.discord.gates import (
    attendance_reminder_gate,
    new_event_post_gate,
    profile_reminder_gate,
    scheduled_event_gate,
    scheduled_event_sync_gate,
    signup_post_channel,
    signup_reminder_gate,
    start_mention_gate,
)
from events.eligibility_contract.reasons import ReasonCode
from events.internal_client import (
    auto_close_event,
    generate_repeater_events,
    get_active_repeaters,
    get_event_for_task,
    get_event_signups,
    get_events_list,
    get_repeater_subscribers,
    purge_signup_records,
    transition_event_state,
)
from events.profile_reminder import build_profile_reminder_dm, profile_gaps
from events.scheduling.fire import fire_due_reminders
from events.signup_post_lock import (
    acquire_lock,
    clear_pending,
    mark_dirty,
    mark_pending,
    now_ms,
    release_lock,
)
from events.signup_post_send import run_signup_post
from events.start_mention import build_start_mention_messages, start_mention_payload
from events.utils import starts_in_future
from notifications.dispatch import (
    MemberDM,
    Recipient,
    Render,
    Target,
    send_member_message,
)
from notifications.registry import MessageKey
from telemetry.logging import get_logger

from .logging import (
    _celery_bookend_fields,
    _run_with_bookends,
    _skip_signup_list_unavailable,
)

if TYPE_CHECKING:
    from discordbot.schemas import DiscordEventStateSchema
    from events.schemas import (
        EventSignupSchema,
        EventTaskSchema,
    )

logger = get_logger(__name__)
log = get_logger(__name__)

SIGNUP_POST_LAG_WARN_MS = 10_000


class SignupPostEditFailed(Exception):
    """Discord rejected or dropped a signup post PATCH."""


_SEND_NOT_DELIVERED: dict[SendOutcome, tuple[str, str]] = {
    SendOutcome.IN_FLIGHT: (
        "lease_held_by_another_worker",
        "lease held by another worker",
    ),
    SendOutcome.ALREADY_SENT: ("already_sent", "already sent"),
    SendOutcome.UNAVAILABLE: ("lease_unavailable", "message log unavailable"),
    SendOutcome.FAILED: ("send_failed", "send failed"),
    SendOutcome.UNCERTAIN: ("send_uncertain", "send outcome uncertain"),
}


def _configured_send_not_delivered(
    task_name: str, source: str, event_id: int, sent: SendResult
) -> str:
    """Log why a configured-channel send did not deliver; return a summary."""
    reason, summary = _SEND_NOT_DELIVERED[sent.outcome]
    if sent.outcome in (SendOutcome.IN_FLIGHT, SendOutcome.ALREADY_SENT):
        log.info(
            "configured_send_lease_held",
            system="events",
            subsystem="tasks",
            task=task_name,
            source=source,
            event_id=event_id,
            reason=reason,
        )
        return summary
    failure = sent.failure.log_fields() if sent.failure is not None else {}
    fields: dict[str, Any] = {
        "task": task_name,
        "source": source,
        "event_id": event_id,
        "outcome": sent.outcome.value,
        "reason": reason,
        **failure,
    }
    if sent.outcome == SendOutcome.FAILED:
        log.error(
            "configured_send_not_delivered",
            system="events",
            subsystem="tasks",
            **fields,
        )
    else:
        log.warning(
            "configured_send_not_delivered",
            system="events",
            subsystem="tasks",
            **fields,
        )
    if sent.outcome in (SendOutcome.FAILED, SendOutcome.UNCERTAIN) and sent.failure:
        detail = sent.failure.category.value
        if sent.failure.status is not None:
            detail = f"{detail}, status {sent.failure.status}"
        summary = f"{summary} ({detail})"
    return summary


def _record_reminder_activity(
    event: "EventTaskSchema", action: str, sent: SendResult
) -> None:
    """Link the send's DiscordMessageLog row to the event's Activity Log."""
    guild_id = getattr(event.organization, "discord_server_id", None)
    if not guild_id:
        return
    de_resp = get_or_create_discord_event(event_id=event.pk, guild_id=guild_id)
    if not de_resp or not de_resp.ok:
        return
    create_event_log(
        discord_event_id=de_resp.json().get("id"),
        action=action,
        target_type="DiscordMessageLog",
        message_id=sent.receipt.message_id if sent.receipt else None,
        message_log_id=sent.message_log_id,
        success=sent.outcome == SendOutcome.DELIVERED,
    )


def _flatten_discord_form_errors(errors: dict, path: str = "") -> list[str]:
    found: list[str] = []
    for key, value in errors.items():
        if key == "_errors" and isinstance(value, list):
            found.extend(
                f"{path}: {e.get('message', e) if isinstance(e, dict) else e}"
                for e in value
            )
        elif isinstance(value, dict):
            found.extend(
                _flatten_discord_form_errors(value, f"{path}.{key}" if path else key)
            )
    return found


def _discord_error_message(data: object, status_code: int) -> str:
    if not (isinstance(data, dict) and data.get("message")):
        return f"HTTP {status_code}"
    message = f"{data['message']} (code {data.get('code', '?')}, HTTP {status_code})"
    details = _flatten_discord_form_errors(data.get("errors") or {})
    return f"{message}: {'; '.join(details)}" if details else message


@shared_task(ignore_result=True, soft_time_limit=300, time_limit=360)
def purge_expired_signup_records() -> None:
    max_calls: int = settings.SIGNUP_RECORDS_PURGE_MAX_CALLS
    resume: int | None = None
    for _ in range(max_calls):
        result = purge_signup_records(resume_org_id=resume)
        if result is None:
            log.warning(
                "signup_records_purge_failed", system="events", subsystem="ledger"
            )
            return
        if not result.get("more"):
            return
        resume = result.get("resume_org_id")
    log.info(
        "signup_records_purge_incomplete",
        system="events",
        subsystem="ledger",
        calls=max_calls,
    )


@shared_task
def generate_upcoming_events() -> str:
    """Generate upcoming events for all active repeaters. Runs hourly.

    Calls internal API — no direct ORM access.
    """
    repeaters = get_active_repeaters()
    total = 0
    for repeater in repeaters:
        try:
            count = generate_repeater_events(repeater["pk"])
            total += count
        except Exception as e:
            logger.exception(
                "repeater_events_generate_failed",
                system="events",
                subsystem="tasks",
                repeater_id=repeater["pk"],
                error=str(e),
            )
    return f"Generated {total} events from {len(repeaters)} repeaters"


@shared_task
def cleanup_stale_events() -> str:
    """Auto-close events a day after they end (ends_at, else scheduled_at). Runs hourly.

    - upcoming / signups_open → cancelled (event never started)
    - roll_call / in_progress → completed (event ran but wasn't formally closed)
    """
    cutoff = (datetime.now(tz.utc) - timedelta(days=1)).isoformat()
    counts = {"closed": 0, "skipped": 0, "failed": 0}
    for states in ("upcoming,signups_open", "roll_call,in_progress"):
        events = get_events_list(
            states=states, scheduled_before=cutoff, stale_before=cutoff
        )
        for event in events:
            try:
                result = auto_close_event(event["id"])
            except Exception as e:
                counts["failed"] += 1
                log.exception(
                    "event_auto_close_error",
                    system="events",
                    subsystem="tasks",
                    event_id=event["id"],
                    error=str(e),
                )
                continue
            if result is None:
                counts["failed"] += 1
                log.warning(
                    "event_auto_close_failed",
                    system="events",
                    subsystem="tasks",
                    event_id=event["id"],
                )
                continue
            if result.get("closed"):
                counts["closed"] += 1
                log.info(
                    "event_auto_closed",
                    system="events",
                    subsystem="tasks",
                    event_id=event["id"],
                    state=result.get("state"),
                )
            else:
                counts["skipped"] += 1
                log.info(
                    "event_auto_close_skipped",
                    system="events",
                    subsystem="tasks",
                    event_id=event["id"],
                    state=result.get("state"),
                )

    return (
        f"Auto-closed {counts['closed']}, skipped {counts['skipped']}, "
        f"failed {counts['failed']}"
    )


@shared_task
def open_scheduled_signups() -> str:
    """Open signups for events where signups_open_at has passed. Runs every minute.

    State transition via internal HTTP API (no direct DB writes).
    """
    now = datetime.now(tz.utc).isoformat()
    events = get_events_list(states="upcoming", signups_due_before=now)
    opened = 0
    for event in events:
        try:
            resp = transition_event_state(event["id"], "signups_open")
            if resp and resp.ok:
                opened += 1
                logger.info(
                    "signups_auto_opened",
                    system="events",
                    subsystem="tasks",
                    event_id=event["id"],
                )
            else:
                logger.warning(
                    "signups_auto_open_failed",
                    system="events",
                    subsystem="tasks",
                    event_id=event["id"],
                )
        except Exception as e:
            logger.exception(
                "signups_auto_open_error",
                system="events",
                subsystem="tasks",
                event_id=event["id"],
                error=str(e),
            )
    return f"Opened signups for {opened} events"


@shared_task
def sync_discord_events() -> str:
    """Reconciliation task: ensure Discord matches the DB for all active events.

    Runs every 60 seconds via celery beat. All reads via internal HTTP API.
    """
    structured_log = get_logger(__name__)

    state = get_sync_discord_state()
    if not state:
        structured_log.error(
            "sync_discord_state_fetch_failed",
            system="events",
            subsystem="discord",
        )
        return "Failed: could not fetch sync state"

    existing_logs = {tuple(x) for x in state.existing_logs}
    events_with_signup_post = set(state.events_with_signup)
    events_with_scheduled = set(state.events_with_scheduled)
    events_with_recent_attempt = set(state.events_with_recent_attempt)
    events_with_signup_blocked = set(state.events_with_signup_blocked)

    signup_posts_created = 0
    notices_created = 0
    discord_events_created = 0

    structured_log.info(
        "sync_discord_events_start",
        system="events",
        subsystem="discord",
        active_events=len(state.active_events),
        events_with_signup_post=len(events_with_signup_post),
        events_with_scheduled=len(events_with_scheduled),
        events_with_recent_attempt=len(events_with_recent_attempt),
        events_with_signup_blocked=len(events_with_signup_blocked),
    )

    for event in state.active_events:
        pk = event["pk"]

        # 1. Signup post — only when signups are actually open
        has_signup = (
            pk in events_with_signup_post or ("event_announcement", pk) in existing_logs
        )
        signup_available = bool(
            event["discord_post_signups"] and event["discord_post_signups_channel_id"]
        )
        announcement_available = bool(
            event["discord_announcement"] and event["discord_announcement_channel_id"]
        )
        signup_eligible = (
            event["state"] == "signups_open"
            and (signup_available or announcement_available)
            and not has_signup
            and pk not in events_with_signup_blocked
        )
        if signup_eligible:
            structured_log.info(
                "sync_signup_post_attempt",
                system="events",
                subsystem="discord",
                event_id=pk,
                channel_id=str(
                    event["discord_post_signups_channel_id"]
                    if signup_available
                    else event["discord_announcement_channel_id"]
                ),
            )
            try:
                result = run_signup_post(pk)
                if result.newly_delivered():
                    signup_posts_created += 1
                if result.newly_delivered() and result.persisted:
                    structured_log.info(
                        "sync_signup_post_created",
                        system="events",
                        subsystem="discord",
                        event_id=pk,
                        destination=result.destination,
                    )
                elif result.newly_delivered():
                    structured_log.warning(
                        "sync_signup_post_delivered_unrecorded",
                        system="events",
                        subsystem="discord",
                        event_id=pk,
                        destination=result.destination,
                    )
                else:
                    structured_log.info(
                        "sync_signup_post_not_created",
                        system="events",
                        subsystem="discord",
                        event_id=pk,
                        outcome=result.outcome.value,
                    )
            except Exception as e:
                structured_log.exception(
                    "sync_signup_post_failed",
                    system="events",
                    subsystem="discord",
                    event_id=pk,
                    error=str(e),
                )

        has_scheduled = (
            pk in events_with_scheduled
            or ("create_discord_event", pk) in existing_logs
            or pk in events_with_recent_attempt
        )
        sched_eligible = (
            event["discord_create_event"]
            and event["organization__discord_server_id"]
            and not has_scheduled
            and starts_in_future(event["scheduled_at"])
        )
        if sched_eligible:
            structured_log.info(
                "sync_scheduled_event_attempt",
                system="events",
                subsystem="discord",
                event_id=pk,
                guild_id=str(event.get("organization__discord_server_id") or ""),
            )
            try:
                create_discord_scheduled_event(pk)
                discord_events_created += 1
                structured_log.info(
                    "sync_scheduled_event_created",
                    system="events",
                    subsystem="discord",
                    event_id=pk,
                )
            except Exception as e:
                # create_discord_scheduled_event raises with a Discord
                # error string (PR #222). The structlog event captures it so
                # operators can grep `sync_scheduled_event_failed` in Grafana
                # to find every silent 403/400 without DB diving.
                structured_log.exception(
                    "sync_scheduled_event_failed",
                    system="events",
                    subsystem="discord",
                    event_id=pk,
                    error=str(e),
                )

    structured_log.info(
        "sync_discord_events_complete",
        system="events",
        subsystem="discord",
        active_events=len(state.active_events),
        signup_posts_created=signup_posts_created,
        notices_created=notices_created,
        scheduled_events_created=discord_events_created,
    )
    return (
        f"Scanned {len(state.active_events)} events: "
        f"{signup_posts_created} signup posts, "
        f"{discord_events_created} scheduled events created"
    )


@shared_task(acks_late=True, reject_on_worker_lost=True)
def send_event_announcement(
    event_id: int,
    interaction_id: str | None = None,
    generation: int | None = None,
    manual: bool = False,
    fired_by_user_id: int | None = None,
) -> str:
    """Create an event signup post and an optional announcement notice.

    Returns a summary rendered from the typed signup outcome.
    """
    return _run_with_bookends(
        "send_event_announcement",
        event_id,
        interaction_id,
        lambda: run_signup_post(
            event_id,
            generation=generation,
            manual=manual,
            fired_by_user_id=fired_by_user_id,
        ).summary(),
    )


@shared_task(acks_late=True, reject_on_worker_lost=True)
def send_attendance_reminder(event_id: int) -> str:
    """Post the attendance-confirmation embed to its channel.

    A blank channel falls back to the announcement channel.

    Idempotency via send_to_configured_channel's claim/finalize lease:
    one HTTP send per (source, source_id).
    """

    event = get_event_for_task(event_id)
    if not event:
        return f"Event {event_id} not found"
    channel = attendance_reminder_channel(event)
    gate = attendance_reminder_gate(event)
    if "no_channel" in gate.reasons:
        return f"No channel for event {event_id}"
    if "toggle_off" in gate.reasons:
        return f"Attendance reminder disabled for event {event_id}"

    try:
        result = build_attendance_reminder_embed(event)
    except InternalAPIUnavailable as exc:
        return _skip_signup_list_unavailable("send_attendance_reminder", event_id, exc)
    sent = send_to_configured_channel(
        channel_id=channel,
        expected_guild_id=event.organization.discord_server_id,
        title=event.discord_event_title or event.name,
        embed=result["embed"],
        components=result.get("components"),
        source="attendance_reminder",
        source_id=event.pk,
    )
    if sent.outcome != SendOutcome.DELIVERED:
        summary = _configured_send_not_delivered(
            "send_attendance_reminder", "attendance_reminder", event_id, sent
        )
        return f"Attendance reminder for event {event_id}: {summary}"

    _record_reminder_activity(event, "attendance_reminder", sent)

    return f"Sent attendance reminder for event {event_id}"


@shared_task(acks_late=True, reject_on_worker_lost=True)
def send_profile_reminder(event_id: int) -> str:
    """Post the profile-completion reminder embed to its channel, then DM
    each signup the profile gaps they can fix.

    A blank channel falls back to the announcement channel.

    Idempotency via send_to_configured_channel's lease pattern; the DMs have
    their own lease and per-user ledger keys.
    """

    event = get_event_for_task(event_id)
    if not event:
        return f"Event {event_id} not found"
    channel = profile_reminder_channel(event)
    gate = profile_reminder_gate(event)
    if "no_channel" in gate.reasons:
        return f"No channel for event {event_id}"
    if "toggle_off" in gate.reasons:
        return f"Profile reminder disabled for event {event_id}"

    try:
        signups = get_event_signups(event_id)
        result = build_profile_reminder_embed(event, signups=signups)
    except InternalAPIUnavailable as exc:
        return _skip_signup_list_unavailable("send_profile_reminder", event_id, exc)
    sent = send_to_configured_channel(
        channel_id=channel,
        expected_guild_id=event.organization.discord_server_id,
        title=event.discord_event_title or event.name,
        embed=result["embed"],
        components=result.get("components"),
        source="profile_reminder",
        source_id=event.pk,
    )
    summary: str | None = None
    if sent.outcome == SendOutcome.DELIVERED:
        _record_reminder_activity(event, "profile_reminder", sent)
    else:
        summary = _configured_send_not_delivered(
            "send_profile_reminder", "profile_reminder", event_id, sent
        )

    send_profile_reminder_dms(event, signups)
    if summary is not None:
        return f"Profile reminder for event {event_id}: {summary}"
    return f"Sent profile reminder for event {event_id}"


PROFILE_REMINDER_DM_SOURCE = "profile_reminder_dm"


def send_profile_reminder_dms(
    event: "EventTaskSchema",
    signups: list["EventSignupSchema"],
    fired_by_user_id: int | None = None,
) -> str:
    """DM each active signup the profile gaps they can fix themselves.

    One lease row (source="profile_reminder_dm", channel_id="dm") covers the
    batch; per-user ledger keys make a retried batch skip delivered DMs.
    """
    fields = {"system": "events", "subsystem": "tasks", "event_id": event.pk}
    targets: list[tuple["EventSignupSchema", list[ReasonCode]]] = []
    no_discord = 0
    for signup in signups:
        gaps = profile_gaps(signup)
        if not gaps:
            continue
        if not (signup.user_data and signup.user_data.discordId):
            no_discord += 1
            continue
        targets.append((signup, gaps))
    if not targets:
        logger.info(
            "profile_reminder_dms_none_due", skipped_no_discord=no_discord, **fields
        )
        return f"none due, {no_discord} without Discord"

    claim = claim_discord_message_log_result(
        source=PROFILE_REMINDER_DM_SOURCE,
        source_id=event.pk,
        channel_id="dm",
        embed_data={"type": "profile_reminder_dm", "recipients": len(targets)},
        fired_by_user_id=fired_by_user_id,
    )
    if claim.kind == "held":
        logger.info("profile_reminder_dm_lease_held", reason="lease_held", **fields)
        return "lease held by another worker"
    if claim.log_id is None:
        logger.warning(
            "profile_reminder_dm_lease_unavailable",
            reason="lease_unavailable",
            **fields,
        )
        return "message log unavailable"

    gaps_by_user = {signup.user: gaps for signup, gaps in targets}

    def render(recipient: Recipient, target: Target) -> MemberDM:
        gaps = gaps_by_user[target.user_id]
        payload = build_profile_reminder_dm(event, gaps)
        return MemberDM(
            idempotency_key=profile_reminder_key(
                event_id=event.pk, user_pk=target.user_id
            ),
            subject=(DMSubject.EVENT, event.pk),
            context={"gaps": [str(code) for code in gaps]},
            embed=payload["embed"],
            components=payload["components"],
        )

    try:
        summary = send_member_message(
            MessageKey.EVENT_PROFILE_REMINDER,
            [Recipient(signup.user) for signup, _ in targets],
            organization_id=event.organization_id or None,
            event_id=event.pk,
            dedupe_scope=f"event.profile_reminder:{event.pk}",
            render=render,
        )
    except Exception as exc:
        finalize_discord_message_log(
            claim.log_id,
            success=False,
            response_data={"error": str(exc)},
        )
        raise

    counts = summary.counts()
    success = summary.unavailable == 0 and summary.succeeded
    finalize_discord_message_log(
        claim.log_id,
        success=success,
        response_data={
            "type": "profile_reminder_dm_batch",
            "skipped_no_discord": no_discord,
            **counts,
        },
    )
    logger.info(
        "profile_reminder_dms_sent",
        recipients=len(targets),
        skipped_no_discord=no_discord,
        **counts,
        **fields,
    )
    return ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))


START_MENTION_SOURCE = "start_mention"


@shared_task(acks_late=True, reject_on_worker_lost=True)
def send_start_mention(event_id: int, fired_by_user_id: int | None = None) -> str:
    """Mention in-scope signed-up members in replies to the signup post.

    One lease row (source="start_mention") covers every chunk, so the
    mention fires once per event even with several beat workers.
    """
    return _run_with_bookends(
        "send_start_mention",
        event_id,
        None,
        lambda: _send_start_mention_impl(event_id, fired_by_user_id),
    )


def _send_start_mention_impl(event_id: int, fired_by_user_id: int | None) -> str:
    fields = _celery_bookend_fields("send_start_mention", event_id, None)
    if check_message_log_exists(START_MENTION_SOURCE, event_id):
        return f"Already fired or in progress: start mention for event {event_id}"

    event = get_event_for_task(event_id)
    if not event:
        return f"Event {event_id} not found"
    manual = fired_by_user_id is not None
    gate = start_mention_gate(event, manual=manual)
    if "state_not_open_or_roll_call" in gate.reasons:
        return f"Skipped: event state is {event.state}"
    if "toggle_off" in gate.reasons:
        return f"Start mention disabled for event {event_id}"

    discord_state = get_discord_event_state(event_id)
    gate = start_mention_gate(event, discord_state=discord_state, manual=manual)
    if "no_signup_post_yet" in gate.reasons:
        log.info("start_mention_no_signup_post", reason="no_signup_post", **fields)
        return f"Skipped: no signup post for event {event_id}"
    channel_id = _resolve_signup_edit_channel(discord_state, fields)

    try:
        signups = get_event_signups(event_id)
    except InternalAPIUnavailable as exc:
        return _skip_signup_list_unavailable("send_start_mention", event_id, exc)

    preview = build_start_mention_messages(event, signups)
    chunks = preview.chunks
    counts = {
        "mentioned": preview.mentioned,
        "skipped_no_discord_id": preview.skipped_no_discord_id,
        "chunks": len(chunks),
    }

    claim = claim_discord_message_log_result(
        source=START_MENTION_SOURCE,
        source_id=event_id,
        channel_id=str(channel_id),
        embed_data={"type": "start_mention", **counts},
        fired_by_user_id=fired_by_user_id,
    )
    if claim.kind == "held":
        log.info("start_mention_lease_held", reason="lease_held", **fields)
        return f"Start mention for event {event_id}: lease held by another worker"
    if claim.log_id is None:
        log.warning(
            "start_mention_lease_unavailable", reason="lease_unavailable", **fields
        )
        return f"Start mention for event {event_id}: message log unavailable"
    log_pk = claim.log_id

    message_ids: list[str] = []
    failed = 0
    try:
        for index, chunk in enumerate(chunks):
            payload = start_mention_payload(chunk, discord_state.signup_message_id)
            try:
                data, _status = sync_send_embed_with_components_no_log(
                    channel_id=channel_id,
                    embed=payload["embeds"],
                    content=payload["content"],
                    allowed_mentions=payload["allowed_mentions"],
                    message_reference=payload["message_reference"],
                )
                message_ids.append(str(data.get("id")))
            except req.RequestException as exc:
                failed += 1
                log.error(
                    "start_mention_chunk_failed",
                    chunk=index,
                    error=str(exc),
                    **fields,
                )
    except Exception as exc:
        finalize_discord_message_log(
            log_pk,
            success=False,
            response_data={"error": str(exc), "sent": len(message_ids), **counts},
        )
        raise

    finalize_discord_message_log(
        log_pk,
        success=bool(message_ids) or not chunks,
        discord_message_id=message_ids[0] if message_ids else None,
        response_data={
            "type": "start_mention_batch",
            "message_ids": message_ids,
            "failed": failed,
            **counts,
        },
    )
    log.info(
        "start_mention_sent",
        sent=len(message_ids),
        failed=failed,
        **counts,
        **fields,
    )

    guild_id = event.organization.discord_server_id
    if guild_id and message_ids:
        de_resp = get_or_create_discord_event(event_id=event.pk, guild_id=guild_id)
        if de_resp and de_resp.ok:
            create_event_log(
                discord_event_id=de_resp.json().get("id"),
                action=START_MENTION_SOURCE,
                target_type="DiscordMessageLog",
                message_id=message_ids[0],
                message_log_id=log_pk,
                success=failed == 0,
            )

    return (
        f"Mentioned {counts['mentioned']} members in {len(message_ids)} messages "
        f"for event {event_id}"
    )


@shared_task(bind=True)
def send_signup_update(
    self: Task, event_id: int, interaction_id: str | None = None, busy_passes: int = 0
) -> str:
    """Edit the original announcement embed with updated signup lists.

    One run per event at a time: a run that finds the edit lock held
    reschedules itself. A failed read or PATCH retries up to
    SIGNUP_POST_READ_RETRIES times, then drops the change's dirty time. Tries
    DiscordEvent.signup_message first, falls back to DiscordMessageLog for
    pre-migration events.
    """
    return _run_with_bookends(
        "send_signup_update",
        event_id,
        interaction_id,
        lambda: _serialised_signup_update(self, event_id, interaction_id, busy_passes),
    )


def _reschedule_signup_update(
    event_id: int, interaction_id: str | None, busy_passes: int
) -> None:
    send_signup_update.apply_async(
        (event_id,),
        {"interaction_id": interaction_id, "busy_passes": busy_passes},
        countdown=settings.SIGNUP_POST.retry_seconds,
    )


def _serialised_signup_update(
    task: Task, event_id: int, interaction_id: str | None, busy_passes: int
) -> str:
    fields = _celery_bookend_fields("send_signup_update", event_id, interaction_id)
    config = settings.SIGNUP_POST
    token = acquire_lock(event_id)
    if token is None:
        log.debug("signup_update_lock_busy", busy_passes=busy_passes, **fields)
        if busy_passes == config.busy_warn_passes:
            log.warning(
                "signup_update_lock_stalled",
                busy_passes=busy_passes,
                waited_seconds=busy_passes * config.retry_seconds,
                **fields,
            )
        _reschedule_signup_update(event_id, interaction_id, busy_passes + 1)
        return f"Rescheduled: signup post for event {event_id} is being edited"

    # Cleared before the read, so a change during this run queues another.
    dirty_since_ms = clear_pending(event_id)
    try:
        return _send_signup_update_impl(event_id, interaction_id, dirty_since_ms)
    except (InternalAPIUnavailable, SignupPostEditFailed) as exc:
        attempt = task.request.retries
        exhausted = attempt >= config.read_retries
        if isinstance(exc, InternalAPIUnavailable):
            outcome = _skip_signup_list_unavailable(
                "send_signup_update",
                event_id,
                exc,
                attempt=attempt,
                retries_exhausted=exhausted,
            )
        else:
            outcome = f"Failed: could not edit announcement for event {event_id}"
        if exhausted:
            log.warning(
                "signup_post_edit_dropped",
                reason=type(exc).__name__,
                attempts=attempt + 1,
                dirty_since_ms=dirty_since_ms,
                **fields,
            )
            return outcome
        # Restore under the lock, or a run taking it in the gap gets a stale lag.
        if dirty_since_ms is not None:
            mark_dirty(event_id, dirty_since_ms)
        queued = mark_pending(event_id)
        release_lock(event_id, token)
        token = None
        if not queued:
            return f"Skipped: a newer edit is queued for event {event_id}"
        raise task.retry(
            countdown=config.retry_seconds, max_retries=config.read_retries
        ) from exc
    except Exception:
        if dirty_since_ms is not None:
            mark_dirty(event_id, dirty_since_ms)
        raise
    finally:
        if token is not None:
            release_lock(event_id, token)


def _resolve_signup_edit_channel(
    discord_state: "DiscordEventStateSchema", fields: dict
) -> str | None:
    """Pick the Discord channel ID to PATCH for a signup-embed edit.

    Forum posts live inside an auto-created thread whose ID Discord treats
    as the "channel" for that message; text posts live directly in their
    channel. Driven explicitly by ``signup_channel_type`` so the worker
    doesn't have to infer from null-vs-set thread_id.

    ``fields`` is the bookend context dict (already carries event_id, task,
    system/subsystem) — pass it through so warnings correlate with the
    surrounding task spans.
    """
    channel_type = discord_state.signup_channel_type
    if channel_type == "forum":
        if not discord_state.signup_thread_id:
            log.warning(
                "forum_post_missing_thread_id",
                signup_message_id=discord_state.signup_message_id,
                signup_channel_id=discord_state.signup_channel_id,
                **fields,
            )
    elif channel_type != "text":
        log.warning(
            "legacy_channel_type",
            signup_message_id=discord_state.signup_message_id,
            has_thread_id=bool(discord_state.signup_thread_id),
            **fields,
        )
    return signup_post_channel(discord_state)


def _log_signup_post_edit_applied(
    fields: dict, message_id: str, dirty_since_ms: int | None
) -> None:
    lag_ms = None if dirty_since_ms is None else max(now_ms() - dirty_since_ms, 0)
    emit = (
        log.warning
        if lag_ms is not None and lag_ms > SIGNUP_POST_LAG_WARN_MS
        else log.info
    )
    emit(
        "signup_post_edit_applied",
        lag_ms=lag_ms,
        message_id=str(message_id),
        **fields,
    )


def _deleted_signup_message_cleared(event_id: int, message_id: str) -> bool:
    resp = clear_event_signup_state(event_id=event_id, expected_message_id=message_id)
    if resp is None or resp.status_code != 200:
        raise InternalAPIUnavailable("signup-recovery")
    try:
        body = resp.json()
    except ValueError as exc:
        raise InternalAPIUnavailable("signup-recovery") from exc
    if not isinstance(body, dict) or type(body.get("cleared")) is not bool:
        raise InternalAPIUnavailable("signup-recovery")
    return body["cleared"]


def _send_signup_update_impl(
    event_id: int, interaction_id: str | None, dirty_since_ms: int | None = None
) -> str:
    fields = _celery_bookend_fields("send_signup_update", event_id, interaction_id)

    event = get_event_for_task(event_id)
    if not event:
        log.warning("signup_update_event_not_found", **fields)
        return f"Failed: event {event_id} not found"

    # Edit-routing recap (matches DiscordEventStateSchema docstring):
    # - channel_type="text"  -> PATCH /channels/{channel_id}/messages/{message_id}
    # - channel_type="forum" -> PATCH /channels/{thread_id}/messages/{message_id}
    # - channel_type=None    -> legacy row; fall back to thread_id or channel_id
    #   and log so we can backfill via a migration.
    edit_channel_id = None
    message_id = None

    discord_state = get_discord_event_state(event_id)
    if (
        discord_state
        and discord_state.signup_posted
        and discord_state.signup_message_id
    ):
        message_id = discord_state.signup_message_id
        edit_channel_id = _resolve_signup_edit_channel(discord_state, fields)

    # Fall back to DiscordMessageLog for pre-migration events
    if not message_id:
        logs = search_message_logs(
            source="event_announcement",
            source_id=event.pk,
            success="true",
            limit=1,
        )
        log_entry = logs[0] if logs else None

        if not log_entry or not log_entry.discord_message_id:
            logger.info(
                "signup_update_no_announcement",
                system="events",
                subsystem="tasks",
                event_id=event.pk,
            )
            return "Skipped: no announcement message"

        message_id = log_entry.discord_message_id
        edit_channel_id = log_entry.channel_id
        response_data = log_entry.response_data or {}
        if response_data.get("id") and response_data.get("message"):
            edit_channel_id = response_data.get("id")

    result = build_announcement_v2(event)

    # Edit the message. sync_edit_message raises MessageDeletedError on the
    # specific "the post is gone" case (Discord 404 + code 10008) and returns
    # None for other transient failures. Treat the typed exception as a
    # signal to clear dedup state so the next sync recreates the post.
    try:
        edited = sync_edit_message(
            channel_id=edit_channel_id,
            message_id=message_id,
            embed=result["embeds"],
            components=result["components"],
        )
    except MessageDeletedError:
        if not _deleted_signup_message_cleared(event.pk, str(message_id)):
            log.warning(
                "signup_message_orphan_not_current",
                channel_id=str(edit_channel_id),
                message_id=str(message_id),
                reason="discord_404_unknown_message",
                **fields,
            )
            return f"Skipped: deleted message is not the current signup post for event {event.pk}"
        log.warning(
            "signup_message_orphaned_recovered",
            channel_id=str(edit_channel_id),
            message_id=str(message_id),
            reason="discord_404_unknown_message",
            **fields,
        )
        return f"Recovered: cleared dedup for event {event.pk} (orphaned message)"

    if edited is None:
        raise SignupPostEditFailed(f"edit failed for event {event.pk}")
    _log_signup_post_edit_applied(fields, message_id, dirty_since_ms)
    return f"Updated announcement for event {event.pk}"


@shared_task
def send_new_event_notification(
    event_id: int, interaction_id: str | None = None
) -> str:
    """Notify Discord channel about a new event from a repeater."""
    return _run_with_bookends(
        "send_new_event_notification",
        event_id,
        interaction_id,
        lambda: _send_new_event_notification_impl(event_id),
    )


def _send_new_event_notification_impl(event_id: int) -> str:
    event = get_event_for_task(event_id)
    if not event:
        return f"Failed: event {event_id} not found"
    channel = new_event_channel(event)
    if "no_channel" in new_event_post_gate(event).reasons:
        return "Skipped: no channel"

    embed = build_new_event_embed(event)
    # Lease-wrapped send: claims (new_event, event_id) before the HTTP POST, so a
    # retry or double dispatch can't double-post the embed.
    sent = send_to_configured_channel(
        channel_id=channel,
        expected_guild_id=event.organization.discord_server_id,
        title=event.discord_event_title or event.name,
        embed=embed,
        source="new_event",
        source_id=event.pk,
    )
    if sent.outcome != SendOutcome.DELIVERED:
        summary = _configured_send_not_delivered(
            "send_new_event_notification", "new_event", event_id, sent
        )
        return f"New event notification for event {event_id}: {summary}"
    return f"Notified new event {event.pk}"


@shared_task
def create_discord_scheduled_event(
    event_id: int, interaction_id: str | None = None
) -> str:
    """Create a Discord scheduled event via the API.

    Stores the scheduled_event_id on the DiscordEvent model and creates
    audit log entries — all via internal HTTP API (no direct DB writes).
    """
    return _run_with_bookends(
        "create_discord_scheduled_event",
        event_id,
        interaction_id,
        lambda: _create_discord_scheduled_event_impl(event_id),
    )


def _create_discord_scheduled_event_impl(event_id: int) -> str:
    event = get_event_for_task(event_id)
    if not event:
        return f"Failed: event {event_id} not found"
    gate = scheduled_event_gate(event)
    if "toggle_off" in gate.reasons:
        return "Skipped: discord_create_event disabled"
    guild_id = event.organization.discord_server_id
    if "no_discord_server" in gate.reasons:
        return "Skipped: no discord_server_id on organization"
    if "start_in_past" in gate.reasons:
        log.info(
            "discord_scheduled_event_skipped_past_start",
            system="events",
            subsystem="discord",
            event_id=event_id,
        )
        return "Skipped: event start time has passed"

    payload = build_scheduled_event_payload(event)
    url = f"{DISCORD_API_BASE}/guilds/{guild_id}/scheduled-events"

    de_resp = get_or_create_discord_event(event_id=event.pk, guild_id=guild_id)
    if not de_resp or not de_resp.ok:
        logger.error(
            "discord_event_get_or_create_failed",
            system="events",
            subsystem="tasks",
            event_id=event.pk,
        )
        return "Failed: could not get/create DiscordEvent"
    discord_event_pk = de_resp.json().get("id")

    try:
        response = req.post(url, json=payload, headers=_get_headers())
        data = response.json()
        success = response.status_code in (200, 201)

        # Extract the Discord-side error message from the response body
        # (`{"message": "Missing Permissions", "code": 50013}` etc.) so the
        # audit log surfaces it without anyone having to dig through
        # response_data JSON. Default to the raw status when Discord
        # didn't send a structured body.
        error_message = (
            "" if success else _discord_error_message(data, response.status_code)
        )

        # Legacy log via internal API
        create_message_log(
            channel_id=guild_id,
            embed_data=payload,
            source="create_discord_event",
            source_id=event.pk,
            discord_message_id=data.get("id") if isinstance(data, dict) else None,
            status_code=response.status_code,
            response_data=data,
            success=success,
        )

        if success and isinstance(data, dict) and data.get("id"):
            update_discord_event(discord_event_pk, scheduled_event_id=data["id"])

        create_event_log(
            discord_event_id=discord_event_pk,
            action="create_scheduled_event",
            target_type="DiscordEvent",
            status_code=response.status_code,
            response_data=data,
            success=success,
            error_message=error_message,
        )

        if not success:
            # Raise so the caller (sync_discord_events) logs an accurate
            # "Sync: failed Discord scheduled event ..." line instead of
            # "Sync: created ..." — the silent-success bug that caused 20+
            # invisible 403 Missing-Permissions failures on prod (0.9.49).
            logger.error(
                "discord_scheduled_event_create_failed",
                system="events",
                subsystem="tasks",
                event_id=event.pk,
                reason=error_message,
            )
            raise RuntimeError(
                f"Discord scheduled-event create failed for event {event.pk}: "
                f"{error_message}"
            )

        return f"Created Discord event for event {event.pk}"
    except RuntimeError:
        # Pass through — already logged + DiscordEventLog written above.
        # Without this filter, the broader except below would double-log and
        # turn the RuntimeError into a "Failed: ..." return string, swallowing
        # the signal the caller (sync_discord_events) relies on.
        raise
    except Exception as e:
        create_message_log(
            channel_id=guild_id,
            embed_data=payload,
            source="create_discord_event",
            source_id=event.pk,
            success=False,
        )
        create_event_log(
            discord_event_id=discord_event_pk,
            action="create_scheduled_event",
            target_type="DiscordEvent",
            success=False,
            error_message=str(e),
        )
        logger.exception(
            "discord_scheduled_event_create_error",
            system="events",
            subsystem="tasks",
            event_id=event.pk,
            error=str(e),
        )
        return f"Failed: {e}"


@shared_task
def delete_discord_scheduled_event(guild_id: str, scheduled_event_id: str) -> str:
    """Delete a live Discord guild scheduled event.

    Idempotent: a 404 (already gone) counts as success. Nothing else in the app
    removes scheduled events, so this must run whenever an Event or its series is
    deleted — otherwise the event is orphaned on the guild and sync_discord_events
    keeps it alive as a "ghost".
    """
    if not guild_id or not scheduled_event_id:
        return "Skipped: missing guild_id or scheduled_event_id"
    url = f"{DISCORD_API_BASE}/guilds/{guild_id}/scheduled-events/{scheduled_event_id}"
    try:
        response = req.delete(url, headers=_get_headers())
        if response.status_code not in (204, 404):
            logger.error(
                "discord_scheduled_event_delete_failed",
                system="events",
                subsystem="tasks",
                guild_id=guild_id,
                scheduled_event_id=scheduled_event_id,
                status_code=response.status_code,
            )
        return (
            f"Deleted Discord scheduled event {scheduled_event_id} "
            f"(HTTP {response.status_code})"
        )
    except Exception as e:
        logger.exception(
            "discord_scheduled_event_delete_error",
            system="events",
            subsystem="tasks",
            guild_id=guild_id,
            scheduled_event_id=scheduled_event_id,
            error=str(e),
        )
        return f"Failed: {e}"


@shared_task
def sync_discord_event_signups(event_id: int, interaction_id: str | None = None) -> str:
    """Sync signup count to Discord scheduled event description."""
    return _run_with_bookends(
        "sync_discord_event_signups",
        event_id,
        interaction_id,
        lambda: _sync_discord_event_signups_impl(event_id),
    )


def _sync_discord_event_signups_impl(event_id: int) -> str:
    event = get_event_for_task(event_id)
    if not event:
        return f"Failed: event {event_id} not found"
    if (
        "toggle_off"
        in scheduled_event_sync_gate(event, scheduled_event_message_id=None).reasons
    ):
        return "Skipped: sync disabled"
    creation_log = get_first_message_log("create_discord_event", event.pk)
    gate = scheduled_event_sync_gate(
        event,
        scheduled_event_message_id=(
            creation_log.discord_message_id if creation_log else None
        ),
    )
    if "no_scheduled_event_yet" in gate.reasons:
        return "Skipped: no Discord event found"

    guild_id = event.organization.discord_server_id
    discord_event_id = creation_log.discord_message_id
    active, confirmed = event.signup_count, event.confirmed_count
    payload = build_scheduled_event_sync_payload(event, active, confirmed)
    url = f"{DISCORD_API_BASE}/guilds/{guild_id}/scheduled-events/{discord_event_id}"
    try:
        response = req.patch(url, json=payload, headers=_get_headers())
        create_message_log(
            channel_id=guild_id,
            embed_data=payload,
            source="sync_discord_signups",
            source_id=event.pk,
            status_code=response.status_code,
            response_data=response.json(),
            success=response.status_code == 200,
        )
        return f"Synced signups for event {event.pk}"
    except Exception as e:
        logger.exception(
            "discord_signups_sync_error",
            system="events",
            subsystem="tasks",
            event_id=event.pk,
            error=str(e),
        )
        return f"Failed: {e}"


@shared_task
def mark_interested_discord_event(
    event_id: int, user_id: int, interaction_id: str | None = None
) -> str:
    """Mark a user as 'interested' on the Discord scheduled event."""
    return _run_with_bookends(
        "mark_interested_discord_event",
        event_id,
        interaction_id,
        lambda: _mark_interested_discord_event_impl(event_id, user_id),
        user_id=user_id,
    )


def _mark_interested_discord_event_impl(event_id: int, user_id: int) -> str:
    event = get_event_for_task(event_id)
    if not event:
        return f"Failed: event {event_id} not found"
    if not event.discord_mark_interested:
        return "Skipped: mark_interested disabled"

    user_resp = transport.api_get(f"/users/{user_id}/")
    if not user_resp or not user_resp.ok:
        return f"Skipped: user {user_id} not found"
    user_data = user_resp.json()
    discord_id = user_data.get("discordId")
    if not discord_id:
        return "Skipped: user has no discordId"

    creation_log = get_first_message_log("create_discord_event", event.pk)
    if not creation_log or not creation_log.discord_message_id:
        return "Skipped: no Discord event found"

    guild_id = event.organization.discord_server_id
    discord_event_id = creation_log.discord_message_id
    url = (
        f"{DISCORD_API_BASE}/guilds/{guild_id}/scheduled-events"
        f"/{discord_event_id}/users/{discord_id}"
    )
    try:
        response = req.put(url, headers=_get_headers())
        return f"Marked user {user_id} interested: {response.status_code}"
    except Exception as e:
        logger.exception(
            "discord_mark_interested_error",
            system="events",
            subsystem="tasks",
            event_id=event.pk,
            user_id=user_id,
            error=str(e),
        )
        return f"Failed: {e}"


@shared_task
def fire_event_reminder(
    event_id: int, reminder_type: str, fired_by_user_id: int | None = None
) -> str:
    """Manually fire a specific reminder for a specific event.

    Bypasses time threshold checks but respects idempotency via message log.
    Called from the admin "Fire" button, not from celery beat.
    """

    REMINDER_MAP = {
        "signup_reminder": ("signup_reminder", build_signup_reminder_embed),
        "confirm_attendance": ("attendance_reminder", build_attendance_reminder_embed),
        "profile_reminder": ("profile_reminder", build_profile_reminder_embed),
    }

    if reminder_type not in REMINDER_MAP:
        return f"Unknown reminder type: {reminder_type}"

    source, builder = REMINDER_MAP[reminder_type]

    if check_message_log_exists(source, event_id):
        return f"Already fired or in progress: {reminder_type} for event {event_id}"

    event = get_event_for_task(event_id)
    if not event:
        return f"Event {event_id} not found"

    channel = reminder_channel(event, reminder_type)
    if not channel:
        return f"No channel configured for event {event_id}"

    try:
        result = builder(event)
    except InternalAPIUnavailable as exc:
        return _skip_signup_list_unavailable("fire_event_reminder", event_id, exc)
    sent = send_to_configured_channel(
        channel_id=channel,
        expected_guild_id=event.organization.discord_server_id,
        title=event.discord_event_title or event.name,
        embed=result["embed"],
        components=result.get("components"),
        source=source,
        source_id=event.pk,
        fired_by_user_id=fired_by_user_id,
    )
    if sent.outcome in (SendOutcome.IN_FLIGHT, SendOutcome.ALREADY_SENT):
        summary = _configured_send_not_delivered(
            "fire_event_reminder", source, event_id, sent
        )
        return f"{reminder_type} for event {event_id}: {summary}"

    _record_reminder_activity(event, source, sent)
    if reminder_type == "profile_reminder":
        try:
            signups = get_event_signups(event_id)
        except InternalAPIUnavailable as exc:
            _skip_signup_list_unavailable("fire_event_reminder", event_id, exc)
        else:
            send_profile_reminder_dms(event, signups, fired_by_user_id)
    if sent.outcome != SendOutcome.DELIVERED:
        summary = _configured_send_not_delivered(
            "fire_event_reminder", source, event_id, sent
        )
        return f"Failed to fire {reminder_type} for event {event_id}: {summary}"
    return f"Fired {reminder_type} for event {event_id}"


@shared_task(acks_late=True, reject_on_worker_lost=True)
def check_event_reminders() -> str:
    """Beat-scheduled every 30s. Delegates to the registry-driven fire path.

    All reminder dispatch logic lives in events.scheduling.fire — the
    polling task is a thin wrapper so beat re-uses its existing schedule
    name and cadence.

    Idempotency:
        DiscordMessageLog IS cached by cacheops (60-min TTL, invalidated
        on insert). The check_message_log_exists short-circuit in
        fire_due_reminders is a load-shedder — most polls hit it and skip
        dispatch entirely. The actual correctness primitive is the partial
        unique index on (source, source_id) WHERE success IS NOT FALSE,
        which raises IntegrityError if two workers race past the cached
        exists() check. Stale leases (NULL >5min, False >1hr) are reaped
        by sweep_stale_discord_leases.
    """

    return fire_due_reminders()


TEST_FAKE_MESSAGE_ID = "test-fake-message-id"


class EventDMCreateFailed(RuntimeError):
    pass


def _subscriber_reminder_render(
    *,
    event_id: int,
    repeater_id: int | None,
    discord_event_pk: int | None,
    org_users: dict[int, int | None],
    payload: dict[str, Any],
    digest: str,
    event_dms: dict[int, int],
) -> Render:
    def render(recipient: Recipient, target: Target) -> MemberDM:
        user_pk = target.user_id

        def on_claimed(ledger_id: int, _status: DMStatus) -> None:
            org_user_pk = org_users.get(user_pk)
            if not org_user_pk:
                return
            resp = create_event_dm(
                discord_event=discord_event_pk,
                org_user=org_user_pk,
                dm_type=DMType.SIGNUP_REMINDER,
                delivered=False,
                ledger_entry=ledger_id,
            )
            if not resp or not resp.ok:
                raise EventDMCreateFailed(
                    f"create_event_dm failed: {resp.status_code if resp else 'no response'}"
                )
            event_dms[user_pk] = resp.json().get("id")

        return MemberDM(
            idempotency_key=signup_reminder_key(event_id=event_id, user_pk=user_pk),
            subject=(DMSubject.EVENT, event_id),
            context={
                "discord_event_id": discord_event_pk,
                "repeater_id": repeater_id,
                "live_v2": True,
                "live_digest": digest,
            },
            components=payload["components"],
            flags=payload["flags"],
            allowed_mentions=payload["allowed_mentions"],
            on_claimed=on_claimed,
        )

    return render


@shared_task(acks_late=True, reject_on_worker_lost=True)
def send_subscriber_notifications(event_id: int) -> str:
    """Send signup reminder DMs to repeater subscribers who haven't signed up.

    Wraps the entire subscriber-DM loop in a lease so concurrent dispatches
    cannot iterate the subscriber set twice. The lease row uses channel_id="dm"
    as a sentinel (DMs aren't per-channel) and the common signup-reminder
    payload as embed_data — the partial unique constraint keys on
    (source="signup_reminder", source_id=event_id) only.

    Filters out subscribers who already have an EventSignup for this event.
    The rest go through ``send_member_message``: opted-out members are
    suppressed, the ledger row is claimed, the DiscordEventDM
    (delivered=False) is created from the claim hook, then the DM is sent and
    the record updated with the delivery status.

    Paced by the shared Discord token bucket in ``_rate_limited_request``.
    """

    event = get_event_for_task(event_id)
    if not event:
        return f"Event {event_id} not found"

    if "not_a_series" in signup_reminder_gate(event).reasons:
        return "No repeater"

    discord_state = get_discord_event_state(event_id)
    if (
        "no_discord_server"
        in signup_reminder_gate(event, discord_state=discord_state).reasons
    ):
        return "No Discord event"
    discord_event_pk = discord_state.discord_event_pk

    # Read signups before claiming the lease, so a failed
    # read neither DMs users who already signed up nor strands a lease.
    try:
        all_signups = get_event_signups(event_id)
    except InternalAPIUnavailable as exc:
        return _skip_signup_list_unavailable(
            "send_subscriber_notifications", event_id, exc
        )
    payload = build_subscriber_dm_v2(event, signup_count=event.signup_count)
    digest = live_component_digest(payload["components"])

    # Claim the lease BEFORE iterating subscribers. Concurrent dispatches
    # hit the partial unique constraint and come back "held" — exit cleanly
    # so we don't double-DM the entire subscriber set.
    claim = claim_discord_message_log_result(
        source="signup_reminder",
        source_id=event_id,
        channel_id="dm",
        embed_data=payload,
    )
    if claim.kind == "held":
        logger.info(
            "signup_reminder_lease_held",
            system="events",
            subsystem="tasks",
            event_id=event_id,
            reason="lease_held_by_another_worker",
        )
        return f"Signup reminder for event {event_id}: lease held by another worker"
    if claim.log_id is None:
        logger.warning(
            "signup_reminder_lease_unavailable",
            system="events",
            subsystem="tasks",
            event_id=event_id,
            reason="lease_unavailable",
        )
        return f"Signup reminder for event {event_id}: message log unavailable"
    log_pk = claim.log_id

    signed_up_user_pks = {s.user for s in all_signups if s.status != "cancelled"}

    subscribers = get_repeater_subscribers(event.event_repeater_id)

    targets = [s for s in subscribers if s.user_pk not in signed_up_user_pks]
    already_signed_up = len(subscribers) - len(targets)
    event_dms: dict[int, int] = {}

    def on_outcome(recipient: Recipient, outcome: DMOutcome) -> None:
        dm_pk = event_dms.get(recipient.user_id or 0)
        if dm_pk and outcome.status in (DMStatus.SENT, DMStatus.SKIPPED_TEST_MODE):
            update_event_dm(
                dm_pk,
                message_id=outcome.message_id or TEST_FAKE_MESSAGE_ID,
                sent_at=datetime.now(tz.utc).isoformat(),
                delivered=True,
            )

    try:
        summary = send_member_message(
            MessageKey.SERIES_SIGNUP_REMINDER,
            [Recipient(sub.user_pk) for sub in targets],
            organization_id=event.organization_id or None,
            event_id=event_id,
            dedupe_scope=f"series.signup_reminder:{event_id}",
            render=_subscriber_reminder_render(
                event_id=event_id,
                repeater_id=event.event_repeater_id,
                discord_event_pk=discord_event_pk,
                org_users={sub.user_pk: sub.org_user_pk for sub in targets},
                payload=payload,
                digest=digest,
                event_dms=event_dms,
            ),
            on_outcome=on_outcome,
        )
    except Exception as exc:
        # Finalize as failure so the sweeper ages this out and admins can
        # investigate via the row's response_data
        finalize_discord_message_log(
            log_pk,
            success=False,
            response_data={"error": str(exc)},
        )
        raise

    counts = summary.counts()
    test_mode = counts[DMStatus.SKIPPED_TEST_MODE]
    sent = counts[DMStatus.SENT] + test_mode
    duplicate = counts["duplicate"]
    opted_out = summary.opted_out
    ledger_unavailable = summary.unavailable
    skipped = (
        already_signed_up + duplicate + opted_out + counts[DMStatus.SKIPPED_NO_DISCORD]
    )
    failed = len(summary.results) - sent - duplicate - opted_out
    failed -= counts[DMStatus.SKIPPED_NO_DISCORD]
    # An unreachable ledger or notifications API fails the batch so the lease
    # retry runs; dedupe and idempotency keys turn already-sent subscribers
    # into duplicates. A batch with nobody left to DM is done, not failed.
    success = ledger_unavailable == 0 and (
        (sent + duplicate + opted_out) > 0 or failed == 0
    )
    finalize_discord_message_log(
        log_pk,
        success=success,
        response_data={
            "type": "signup_reminder_batch",
            "sent": sent,
            "skipped": skipped,
            "failed": failed,
            "duplicate": duplicate,
            "skipped_test_mode": test_mode,
            "opted_out": opted_out,
            "ledger_unavailable": ledger_unavailable,
        },
    )

    logger.info(
        "signup_reminder_dms_sent",
        system="events",
        subsystem="tasks",
        event_id=event_id,
        sent=sent,
        skipped=skipped,
        failed=failed,
        duplicate=duplicate,
        opted_out=opted_out,
        ledger_unavailable=ledger_unavailable,
    )
    return f"Sent {sent} DMs, skipped {skipped}, failed {failed} for event {event_id}"
