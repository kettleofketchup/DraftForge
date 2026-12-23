"""Celery tasks that send member messages. No database access."""

from celery import shared_task

from discordbot.dm_keys import (
    on_behalf_signup_notice_key,
    web_signup_confirmation_key,
)
from discordbot.models import DMSubject
from notifications.dispatch import MemberDM, Recipient, Target, send_member_message
from telemetry.logging import get_logger

log = get_logger(__name__)


@shared_task(acks_late=True, reject_on_worker_lost=True)
def send_signup_receipt(
    message_key: str,
    user_id: int,
    event_id: int,
    attempt_id: str,
    result: str,
    content: str,
    source: str = "web",
) -> str:
    """DM a web or on-behalf signup's receipt (or reachability check) through
    the choke point."""
    key = (
        on_behalf_signup_notice_key(attempt_id=attempt_id)
        if source == "on_behalf"
        else web_signup_confirmation_key(attempt_id=attempt_id)
    )

    def render(_: Recipient, __: Target) -> MemberDM:
        return MemberDM(
            idempotency_key=key,
            subject=(DMSubject.EVENT, event_id),
            context={"result": result, "source": source, "attempt_id": attempt_id},
            content=content,
            allowed_mentions={"parse": []},
        )

    summary = send_member_message(
        message_key,
        [Recipient(user_id)],
        organization_id=None,
        event_id=event_id,
        dedupe_scope=f"{source}_signup:{attempt_id}",
        render=render,
    )
    return ", ".join(f"{k} {v}" for k, v in sorted(summary.counts().items()))
