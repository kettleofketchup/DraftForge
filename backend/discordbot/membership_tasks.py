from celery import Task, shared_task
from django.conf import settings

from discordbot.internal_client.membership_sync import MembershipSyncClient
from discordbot.membership_limits import TASK_HARD_LIMIT_S, TASK_SOFT_LIMIT_S
from discordbot.membership_worker import dispatch


@shared_task(
    bind=True,
    ignore_result=True,
    soft_time_limit=TASK_SOFT_LIMIT_S,
    time_limit=TASK_HARD_LIMIT_S,
)
def dispatch_membership_sync(self: Task) -> None:
    if settings.TEST:
        return
    dispatch(MembershipSyncClient(), token=settings.DISCORD_BOT_TOKEN)
