from celery import shared_task

from opsnotices.internal_client import purge_ops_notices
from telemetry.logging import get_logger

log = get_logger(__name__)


@shared_task(ignore_result=True, soft_time_limit=300, time_limit=360)
def purge_expired_ops_notices() -> None:
    if purge_ops_notices() is None:
        log.warning(
            "ops_notice_purge_failed", system="opsnotices", subsystem="retention"
        )
