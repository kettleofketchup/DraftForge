"""Season notice delivery. Workers have no database: the backend plans and records."""

from celery import shared_task
from django.conf import settings

from discordbot.delivery_types import SendOutcome
from discordbot.dm.keys import season_notice_key
from discordbot.models import DMSubject
from discordbot.utils import send_to_configured_channel
from notifications.dispatch import (
    DispatchSummary,
    MemberDM,
    Recipient,
    Target,
    send_member_message,
)
from seasons import internal_client
from seasons.notices.schemas import (
    ChannelOutcomeLiteral,
    ChannelPart,
    ChannelReport,
    DmPart,
    DmReport,
    DmResult,
    FinishBody,
)
from telemetry.logging import get_logger

log = get_logger(__name__)

_OUTCOMES: dict[SendOutcome, ChannelOutcomeLiteral] = {
    SendOutcome.DELIVERED: "delivered",
    SendOutcome.ALREADY_SENT: "delivered",
    SendOutcome.FAILED: "failed",
    SendOutcome.UNCERTAIN: "uncertain",
    SendOutcome.IN_FLIGHT: "unavailable",
    SendOutcome.UNAVAILABLE: "unavailable",
}


def _report(summary: DispatchSummary) -> DmReport:
    results: list[DmResult] = []
    for result in summary.results:
        assert result.recipient.user_id is not None
        outcome = result.outcome
        ledger_status = outcome.ledger_status if outcome is not None else None
        results.append(
            DmResult(
                user_id=result.recipient.user_id,
                status=str(result.status),
                from_ledger=outcome is not None,
                ledger_status=None if ledger_status is None else str(ledger_status),
            )
        )
    return DmReport(
        results=results,
        auth_rejected=summary.auth_rejected,
        unrecorded=summary.unrecorded,
    )


def _send_dms(notice_id: int, message_key: str, dm: DmPart) -> DmReport:
    def render(recipient: Recipient, target: Target) -> MemberDM:
        return MemberDM(
            idempotency_key=season_notice_key(
                notice_id=notice_id, user_pk=target.user_id
            ),
            subject=(DMSubject.SEASON, dm.season_id),
            context=dm.context,
            content=dm.content,
            components=dm.components,
            allowed_mentions={"parse": []},
        )

    return _report(
        send_member_message(
            message_key,
            [Recipient(user_id=user_id) for user_id in dm.user_ids],
            organization_id=dm.organization_id,
            render=render,
            dedupe_scope=f"season_notice:{notice_id}",
        )
    )


def _post(notice_id: int, token: str, part: ChannelPart) -> ChannelReport:
    # A restored production database must not reach real channels.
    if settings.TEST:
        return ChannelReport(outcome="test_mode")
    result = send_to_configured_channel(
        part.channel_id,
        part.guild_id,
        part.embed,
        title=part.title,
        content=part.content,
        components=part.components,
        allowed_mentions=part.allowed_mentions,
        source="season_notice",
        source_id=notice_id,
        before_post=lambda _: internal_client.start_channel(notice_id, token),
        limiter_timeout_fails=True,
    )
    return ChannelReport(outcome=_OUTCOMES[result.outcome])


# Both limits stay below the 12-minute lease the plan takes on the notice.
@shared_task(
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
    soft_time_limit=600,
    time_limit=660,
)
def deliver_season_notice(notice_id: int) -> None:
    plan = internal_client.plan_notice(notice_id)
    if plan is None or plan.action != "send":
        return
    body = FinishBody(attempt_token=plan.attempt_token)
    # The post goes first: many DMs could outlast the lease.
    if plan.channel is not None:
        body.channel = _post(notice_id, plan.attempt_token, plan.channel)
    if plan.dm is not None:
        body.dm = _send_dms(notice_id, plan.message_key, plan.dm)
    if not internal_client.finish_notice(notice_id, body):
        log.warning(
            "season_notice_finish_refused",
            system="seasons",
            subsystem="notices",
            notice_id=notice_id,
            message_key=plan.message_key,
        )


@shared_task(ignore_result=True, soft_time_limit=50, time_limit=55)
def sweep_season_notices() -> dict[str, int]:
    notice_ids = internal_client.sweep_notices()
    for notice_id in notice_ids:
        deliver_season_notice.delay(notice_id)
    return {"queued": len(notice_ids)}
