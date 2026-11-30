from datetime import datetime, timedelta

from django.db import transaction

from discordbot.dm_ledger import (
    expire_stuck_sending,
    mark_outcomes_reconciled,
    purge_reconciled_outcomes,
)
from discordbot.models import DiscordDMOutcome
from org.api_connections.dm_delivery import enqueue_outcome
from org.models import OrgApiDmDelivery
from telemetry.logging import get_logger

log = get_logger(__name__)
RECONCILE_DELAY_SECONDS = 5
RETENTION_DAYS = 30


def reconcile_dm_outcomes(*, now: datetime, limit: int = 200) -> int:
    if limit <= 0:
        return 0
    expire_stuck_sending(now=now, limit=limit)
    ids = list(
        DiscordDMOutcome.objects.filter(
            reconciled_at__isnull=True,
            recorded_at__lt=now - timedelta(seconds=RECONCILE_DELAY_SECONDS),
        )
        .order_by("recorded_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    marked = 0
    for outcome_id in ids:
        try:
            with transaction.atomic():
                outcome = (
                    DiscordDMOutcome.objects.select_for_update()
                    .filter(pk=outcome_id, reconciled_at__isnull=True)
                    .first()
                )
                if outcome is None:
                    continue
                enqueue_outcome(outcome)
                marked += mark_outcomes_reconciled([outcome.pk], now=now)
        except Exception as exc:
            log.error(
                "api_connection_dm_reconcile_failed",
                system="org",
                subsystem="api_connections",
                outcome_id=outcome_id,
                error_code=type(exc).__name__,
            )
    log.info(
        "api_connection_dm_reconciled",
        system="org",
        subsystem="api_connections",
        marked=marked,
        unreconciled=DiscordDMOutcome.objects.filter(
            reconciled_at__isnull=True
        ).count(),
    )
    return marked


def purge_dm_history(*, now: datetime, limit: int = 500) -> int:
    if limit <= 0:
        return 0
    cutoff = now - timedelta(days=RETENTION_DAYS)
    with transaction.atomic():
        ids = list(
            OrgApiDmDelivery.objects.select_for_update()
            .filter(
                state__in=("applied", "superseded", "canceled"), updated_at__lt=cutoff
            )
            .order_by("updated_at", "pk")
            .values_list("pk", flat=True)[:limit]
        )
        OrgApiDmDelivery.objects.filter(pk__in=ids).delete()
    remaining = limit - len(ids)
    return len(ids) + purge_reconciled_outcomes(before=cutoff, limit=remaining)
