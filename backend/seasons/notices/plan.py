"""Claim a notice for one attempt, decide what it sends, and record how it went."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

from django.db import transaction
from django.utils import timezone
from pydantic import ValidationError

from discordbot.models import DiscordMessageLog, DMStatus
from notifications.policy import effective_catalog
from seasons.models import Season, SeasonNotice
from seasons.models.choices import ChannelState, NoticeStatus
from seasons.notices.catalog import CATALOG
from seasons.notices.config import post_channel, resolve_config, sends_dm
from seasons.notices.facts import Situation, current_situation
from seasons.notices.limits import held_until, over_cap
from seasons.notices.recipients import recipient_ids
from seasons.notices.reminders import REMINDER_RETRY, WINDOW_MAX
from seasons.notices.render import render, render_post
from seasons.notices.schemas import (
    ChannelPart,
    ChannelReport,
    DmPart,
    DmReport,
    DmResult,
    FinishBody,
    MessageConfig,
    NoticeFacts,
    NotificationConfig,
    PlanOut,
)
from seasons.notices.targets import discord_organization, mentionable_role
from seasons.selectors import seasons_enabled
from telemetry.logging import get_logger

log = get_logger(__name__)

# Longer than the delivery task may run and than the ledger's stale-claim time.
LEASE = timedelta(minutes=12)
# A DM claim held by another attempt is stale, and so free, after this long.
CLAIM_WAIT = timedelta(minutes=12)
RETRY_MINUTES = (2, 10, 30, 60)
# What DiscordMessageLog files our posts under; the source id is the notice.
POST_SOURCE = "season_notice"

_KEYS: frozenset[str] = frozenset(spec.key for spec in CATALOG)
_FINAL_DM_STATUSES: frozenset[str] = frozenset(
    {
        DMStatus.SENT,
        DMStatus.UNKNOWN,
        DMStatus.SKIPPED_TEST_MODE,
        DMStatus.SKIPPED_NO_DISCORD,
        DMStatus.SKIPPED_DISABLED,
        "suppressed_opt_out",
        "unknown_recipient",
    }
)


class StaleAttempt(Exception):
    """The caller no longer owns the notice; nothing was changed."""


class _Drop(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _Hold(Exception):
    """Nothing is sent yet; the notice is planned again at ``until``."""

    def __init__(self, until: datetime, expires_at: datetime) -> None:
        super().__init__(until)
        self.until = until
        self.expires_at = expires_at


def _log(event: str, notice: SeasonNotice, **fields: object) -> None:
    log.info(
        event,
        system="seasons",
        subsystem="notices",
        notice_id=notice.pk,
        season_id=notice.season_id,
        message_key=notice.message_key,
        status=notice.status,
        attempts=notice.attempts,
        channel_state=notice.channel_state,
        **fields,
    )


def _close(
    notice: SeasonNotice, status: NoticeStatus, reason: str, now: datetime
) -> None:
    notice.status = status
    notice.reason = reason
    notice.attempt_token = ""
    notice.lease_until = None
    notice.finished_at = now


def _retry_minutes(notice: SeasonNotice) -> tuple[int, ...]:
    """One wait after each attempt but the last."""
    if notice.message_key == "season.match_reminder":
        return REMINDER_RETRY
    return RETRY_MINUTES


def _refusal(notice: SeasonNotice, now: datetime) -> str | None:
    if notice.status != NoticeStatus.PENDING:
        return "not_pending"
    if notice.lease_until is not None and notice.lease_until > now:
        return "leased"
    if notice.next_attempt_at > now:
        return "not_due"
    return None


def _settle_lost_post(notice: SeasonNotice) -> None:
    """An earlier attempt began to post and never said how it went."""
    if notice.channel_state != ChannelState.SENDING:
        return
    posted = DiscordMessageLog.objects.filter(
        source=POST_SOURCE, source_id=notice.pk, success=True
    ).exists()
    notice.channel_state = ChannelState.SENT if posted else ChannelState.UNCERTAIN


def _read_facts(notice: SeasonNotice) -> NoticeFacts:
    try:
        return NoticeFacts.model_validate(notice.facts)
    except ValidationError as exc:
        log.error(
            "season_notice_facts_unreadable",
            system="seasons",
            subsystem="notices",
            notice_id=notice.pk,
            message_key=notice.message_key,
        )
        raise _Drop("bad_facts") from exc


def _superseded(notice: SeasonNotice, facts: NoticeFacts) -> bool:
    """A newer notice covers this one even when the match is back at its time."""
    if notice.message_key != "season.match_time_changed" and facts.lead != "late":
        return False
    return SeasonNotice.objects.filter(
        season_id=notice.season_id,
        message_key=notice.message_key,
        pk__gt=notice.pk,
        facts__match_id=facts.match_id,
    ).exists()


def _limit_moves(
    notice: SeasonNotice,
    message: MessageConfig,
    facts: NoticeFacts,
    situation: Situation,
    now: datetime,
) -> None:
    """Over the cap on captains' moves: no post, and DMs only once it settles."""
    until = held_until(notice, facts, situation, now)
    if until is None:
        return
    if notice.channel_state == ChannelState.PENDING:
        notice.channel_state = ChannelState.NONE
    if notice.dm_done or facts.channel_only or not sends_dm(message):
        raise _Drop("rate_limited")
    if now < until:
        assert situation.match is not None and situation.match.scheduled_at is not None
        left = situation.match.scheduled_at - until
        raise _Hold(until, until + min(WINDOW_MAX, left / 2))


def _build_dm(
    notice: SeasonNotice,
    message: MessageConfig,
    facts: NoticeFacts,
    situation: Situation,
) -> DmPart:
    key = notice.message_key
    if not sends_dm(message) or facts.channel_only:
        raise _Drop("nothing_to_send")
    user_ids = recipient_ids(situation, facts.actor_id, message.recipients)
    if not user_ids:
        raise _Drop("no_recipients")
    if over_cap(notice, facts, situation):
        raise _Drop("rate_limited")
    season = situation.season
    org_id = season.league.organization_id
    rendered = render(
        key,
        situation,
        message.custom_text,
        mutable=effective_catalog(org_id).type(key).opt_outable,
    )
    return DmPart(
        user_ids=user_ids,
        organization_id=org_id,
        season_id=season.pk,
        content=rendered.content,
        components=rendered.components,
        context={
            "notice_id": notice.pk,
            "message_key": key,
            "match_id": situation.match.pk if situation.match else None,
            "team_id": situation.team.pk
            if situation.team and not situation.other_team
            else None,
        },
    )


def _build_channel(
    notice: SeasonNotice,
    config: NotificationConfig,
    message: MessageConfig,
    situation: Situation,
) -> ChannelPart | None:
    """Without the role mention, which needs Discord and so waits for the commit."""
    channel_id = post_channel(config, message)
    if channel_id is None:
        notice.channel_state = ChannelState.NONE
        return None
    organization = discord_organization(situation.season.league)
    if organization is None:
        notice.channel_state = ChannelState.FAILED
        return None
    post = render_post(notice.message_key, situation, message.custom_text)
    return ChannelPart(
        channel_id=channel_id,
        guild_id=organization.discord_server_id,
        title=post.title,
        content=post.content,
        embed=post.embed,
        components=post.components,
        allowed_mentions={"parse": []},
    )


@dataclass(frozen=True, slots=True)
class _Parts:
    dm: DmPart | None = None
    channel: ChannelPart | None = None
    role_id: str | None = None


def _build(notice: SeasonNotice, now: datetime) -> _Parts:
    """What this attempt still has to send. Marks halves that no longer apply."""
    key = notice.message_key
    if notice.expires_at <= now:
        raise _Drop("expired")
    if key not in _KEYS:
        raise _Drop("unknown_message")
    season = Season.objects.select_related("league__organization").get(
        pk=notice.season_id
    )
    if not seasons_enabled(season.league):
        raise _Drop("seasons_off")
    config = resolve_config(season.notifications)
    if not config.enabled:
        raise _Drop("notifications_off")
    message = next(m for m in config.messages if m.key == key)
    if not message.enabled:
        raise _Drop("message_off")
    facts = _read_facts(notice)
    situation = current_situation(key, season, facts, now)
    if situation is None or _superseded(notice, facts):
        raise _Drop("fact_changed")
    _limit_moves(notice, message, facts, situation, now)
    channel: ChannelPart | None = None
    if notice.channel_state == ChannelState.PENDING:
        channel = _build_channel(notice, config, message, situation)
    dm: DmPart | None = None
    if not notice.dm_done:
        try:
            dm = _build_dm(notice, message, facts, situation)
        except _Drop:
            if channel is None:
                raise
            notice.dm_done = True
    if dm is None and channel is None:
        raise _Drop("nothing_to_send")
    return _Parts(dm, channel, message.mention_role_id)


def _with_role(part: ChannelPart, role_id: str, notice_id: int) -> ChannelPart:
    """The post goes out without the mention when the role may not be used."""
    if not mentionable_role(part.guild_id, role_id):
        log.warning(
            "season_notice_role_left_out",
            system="seasons",
            subsystem="notices",
            notice_id=notice_id,
        )
        return part
    return part.model_copy(
        update={
            "content": f"<@&{role_id}>\n{part.content}",
            "allowed_mentions": {"parse": [], "roles": [role_id]},
        }
    )


def _claim(notice: SeasonNotice, now: datetime) -> _Parts:
    """Take the attempt, or close the notice when nothing is left to send."""
    _settle_lost_post(notice)
    if notice.dm_done and notice.channel_state != ChannelState.PENDING:
        _close(notice, NoticeStatus.DONE, "", now)
        return _Parts()
    if notice.attempts > len(_retry_minutes(notice)):
        # The worker of the last attempt died before it could report.
        if notice.channel_state == ChannelState.PENDING:
            notice.channel_state = ChannelState.FAILED
        _close(notice, NoticeStatus.FAILED, "attempts_exhausted", now)
        return _Parts()
    try:
        parts = _build(notice, now)
    except _Drop as drop:
        # It was tried and never got through, so admins should hear of it.
        if (
            drop.reason == "expired"
            and notice.attempts
            and notice.channel_state == ChannelState.PENDING
        ):
            notice.channel_state = ChannelState.FAILED
        _close(notice, NoticeStatus.DROPPED, drop.reason, now)
        return _Parts()
    notice.attempts += 1
    notice.attempt_token = uuid4().hex
    notice.lease_until = now + LEASE
    return parts


def plan_notice(notice_id: int, *, now: datetime | None = None) -> PlanOut:
    """Claim the notice for one attempt. Raises SeasonNotice.DoesNotExist."""
    now = now or timezone.now()
    with transaction.atomic():
        notice = SeasonNotice.objects.select_for_update().get(pk=notice_id)
        refusal = _refusal(notice, now)
        if refusal is not None:
            return PlanOut(
                action="refused", message_key=notice.message_key, reason=refusal
            )
        try:
            parts = _claim(notice, now)
        except _Hold as hold:
            notice.next_attempt_at = hold.until
            notice.expires_at = max(notice.expires_at, hold.expires_at)
            notice.enqueued_at = None
            notice.save()
            _log("season_notice_planned", notice, action="refused", reason="held")
            return PlanOut(
                action="refused", message_key=notice.message_key, reason="held"
            )
        notice.save()
    channel = parts.channel
    if channel is not None and parts.role_id is not None:
        channel = _with_role(channel, parts.role_id, notice.pk)
    action = "drop" if notice.status != NoticeStatus.PENDING else "send"
    _log("season_notice_planned", notice, action=action, reason=notice.reason)
    return PlanOut(
        action=action,
        message_key=notice.message_key,
        attempt_token=notice.attempt_token,
        reason=notice.reason,
        dm=parts.dm,
        channel=channel,
    )


def start_channel(notice_id: int, token: str, *, now: datetime | None = None) -> bool:
    """Whether the token's attempt may post; it can only once per claim.

    Raises SeasonNotice.DoesNotExist.
    """
    now = now or timezone.now()
    with transaction.atomic():
        notice = SeasonNotice.objects.select_for_update().get(pk=notice_id)
        if (
            notice.status != NoticeStatus.PENDING
            or notice.channel_state != ChannelState.PENDING
            or notice.attempt_token != token
            or notice.lease_until is None
            or notice.lease_until <= now
        ):
            return False
        notice.channel_state = ChannelState.SENDING
        notice.save(update_fields=["channel_state"])
    return True


def _wait_for(result: DmResult, retry_delay: timedelta) -> timedelta | None:
    """How long until this recipient needs another attempt; None when settled."""
    if result.status in _FINAL_DM_STATUSES:
        return None
    if result.status == "duplicate":
        pending = result.from_ledger and result.ledger_status in (
            None,
            DMStatus.PENDING,
        )
        return CLAIM_WAIT if pending else None
    return retry_delay


def _next_wait(report: DmReport | None, retry_delay: timedelta) -> timedelta | None:
    if report is None or not report.results:
        return retry_delay
    waits = [_wait_for(result, retry_delay) for result in report.results]
    if report.auth_rejected or report.unrecorded:
        waits.append(retry_delay)
    return max((wait for wait in waits if wait is not None), default=None)


def _record_post(
    notice: SeasonNotice, report: ChannelReport | None, *, last: bool
) -> None:
    sending = notice.channel_state == ChannelState.SENDING
    if not sending and notice.channel_state != ChannelState.PENDING:
        return
    unsent = ChannelState.FAILED if last else ChannelState.PENDING
    match report.outcome if report is not None else None:
        case "delivered":
            notice.channel_state = ChannelState.SENT
        case "uncertain":
            notice.channel_state = ChannelState.UNCERTAIN
        case "test_mode":
            notice.channel_state = ChannelState.NONE
        case "failed" | "unavailable":
            notice.channel_state = unsent
        case None:
            # Never post again once an attempt may have started.
            notice.channel_state = ChannelState.UNCERTAIN if sending else unsent


def finish_notice(
    notice_id: int, body: FinishBody, *, now: datetime | None = None
) -> None:
    """Raises SeasonNotice.DoesNotExist, or StaleAttempt for an old token."""
    now = now or timezone.now()
    with transaction.atomic():
        notice = SeasonNotice.objects.select_for_update().get(pk=notice_id)
        if (
            notice.status != NoticeStatus.PENDING
            or notice.attempt_token != body.attempt_token
        ):
            raise StaleAttempt
        retries = _retry_minutes(notice)
        last = notice.attempts > len(retries)
        retry_delay = timedelta(minutes=retries[min(notice.attempts, len(retries)) - 1])
        wait: timedelta | None = None
        post_only = notice.dm_done and body.dm is None
        if not notice.dm_done:
            wait = _next_wait(body.dm, retry_delay)
            notice.dm_done = wait is None
        _record_post(notice, body.channel, last=last)
        if notice.channel_state == ChannelState.PENDING:
            wait = max(wait or retry_delay, retry_delay)
        if wait is not None and not last:
            notice.attempt_token = ""
            notice.lease_until = None
            notice.enqueued_at = None
            notice.next_attempt_at = now + wait
        elif not notice.dm_done:
            _close(notice, NoticeStatus.FAILED, "dm_failed", now)
        elif notice.channel_state == ChannelState.FAILED:
            _close(notice, NoticeStatus.FAILED, "channel_failed", now)
        elif post_only and body.channel and body.channel.outcome == "test_mode":
            _close(notice, NoticeStatus.DROPPED, "test_mode", now)
        else:
            _close(notice, NoticeStatus.DONE, "", now)
        notice.save()
    _log("season_notice_finished", notice, reason=notice.reason)
