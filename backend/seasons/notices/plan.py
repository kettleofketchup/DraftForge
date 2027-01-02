"""Claim a notice for one attempt, decide what it sends, and record how it went."""

from datetime import datetime, timedelta
from uuid import uuid4

from django.db import transaction
from django.utils import timezone
from pydantic import ValidationError

from discordbot.models import DMStatus
from notifications.policy import effective_catalog
from seasons.models import Season, SeasonNotice
from seasons.models.choices import NoticeStatus
from seasons.notices.catalog import CATALOG
from seasons.notices.config import resolve_config
from seasons.notices.facts import current_situation
from seasons.notices.limits import over_cap
from seasons.notices.recipients import recipient_ids
from seasons.notices.reminders import REMINDER_RETRY
from seasons.notices.render import render
from seasons.notices.schemas import (
    DmPart,
    DmReport,
    DmResult,
    FinishBody,
    NoticeFacts,
    PlanOut,
)
from seasons.selectors import seasons_enabled
from telemetry.logging import get_logger

log = get_logger(__name__)

# Longer than the delivery task may run and than the ledger's stale-claim time.
LEASE = timedelta(minutes=12)
# A DM claim held by another attempt is stale, and so free, after this long.
CLAIM_WAIT = timedelta(minutes=12)
RETRY_MINUTES = (2, 10, 30, 60)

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


def _build_dm(notice: SeasonNotice, now: datetime) -> DmPart:
    key = notice.message_key
    if notice.expires_at <= now:
        raise _Drop("expired")
    if key not in _KEYS:
        raise _Drop("unknown_message")
    season = Season.objects.select_related("league").get(pk=notice.season_id)
    if not seasons_enabled(season.league):
        raise _Drop("seasons_off")
    config = resolve_config(season.notifications)
    if not config.enabled:
        raise _Drop("notifications_off")
    message = next(m for m in config.messages if m.key == key)
    if not message.enabled:
        raise _Drop("message_off")
    try:
        facts = NoticeFacts.model_validate(notice.facts)
    except ValidationError as exc:
        log.error(
            "season_notice_facts_unreadable",
            system="seasons",
            subsystem="notices",
            notice_id=notice.pk,
            message_key=key,
        )
        raise _Drop("bad_facts") from exc
    situation = current_situation(key, season, facts, now)
    if situation is None:
        raise _Drop("fact_changed")
    user_ids = recipient_ids(situation, facts.actor_id, message.recipients)
    if not user_ids:
        raise _Drop("no_recipients")
    if over_cap(notice, facts, situation):
        raise _Drop("rate_limited")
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
            "team_id": None if situation.other_team else situation.team.pk,
        },
    )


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
        dm: DmPart | None = None
        if notice.attempts > len(_retry_minutes(notice)):
            # The worker of the last attempt died before it could report.
            _close(notice, NoticeStatus.FAILED, "attempts_exhausted", now)
        else:
            try:
                dm = _build_dm(notice, now)
            except _Drop as drop:
                _close(notice, NoticeStatus.DROPPED, drop.reason, now)
            else:
                notice.attempts += 1
                notice.attempt_token = uuid4().hex
                notice.lease_until = now + LEASE
        notice.save()
    action = "drop" if dm is None else "send"
    _log("season_notice_planned", notice, action=action, reason=notice.reason)
    return PlanOut(
        action=action,
        message_key=notice.message_key,
        attempt_token=notice.attempt_token,
        reason=notice.reason,
        dm=dm,
    )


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
        wait = _next_wait(body.dm, retry_delay)
        if wait is None:
            notice.dm_done = True
            _close(notice, NoticeStatus.DONE, "", now)
        elif last:
            _close(notice, NoticeStatus.FAILED, "dm_failed", now)
        else:
            notice.attempt_token = ""
            notice.lease_until = None
            notice.enqueued_at = None
            notice.next_attempt_at = now + wait
        notice.save()
    _log("season_notice_finished", notice, reason=notice.reason)
