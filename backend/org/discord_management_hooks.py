"""Enqueue DF-role syncs when an org roster changes."""

from collections.abc import Iterable

from django.core.cache import cache
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from discordbot.models_server_management import DiscordServerManagement
from discordbot.server_management.constants import PENDING_TTL_S, pending_key
from discordbot.server_management.tasks import sync_org_discord_management
from org.models import Organization
from org.permissions import org_staff_q
from telemetry.logging import get_logger

log = get_logger(__name__)

SYNC_COUNTDOWN_S = 5
_BROKER_TIMEOUT_S = 0.5
_SYNCING_STATES = (
    DiscordServerManagement.State.ENABLED,
    DiscordServerManagement.State.REVOKING,
)


def _publish(org_id: int, reason: str) -> None:
    celery_app = sync_org_discord_management.app
    transport = dict(celery_app.conf.broker_transport_options or {})
    transport.update(
        socket_connect_timeout=_BROKER_TIMEOUT_S, socket_timeout=_BROKER_TIMEOUT_S
    )
    with celery_app.connection_for_write(
        connect_timeout=_BROKER_TIMEOUT_S, transport_options=transport
    ) as conn:
        sync_org_discord_management.apply_async(
            args=[org_id, reason],
            countdown=SYNC_COUNTDOWN_S,
            retry=False,
            connection=conn,
        )


def enqueue_management_sync(org_id: int, reason: str) -> bool:
    rows = DiscordServerManagement.objects.filter(
        organization_id=org_id, state__in=_SYNCING_STATES
    )
    if not rows.update(sync_generation=F("sync_generation") + 1):
        return False
    key = pending_key(org_id)
    if not cache.add(key, 1, PENDING_TTL_S):
        return False
    try:
        _publish(org_id, reason)
    except Exception:
        cache.delete(key)
        log.warning(
            "dsm_sync_enqueue_failed",
            system="discord",
            subsystem="server_management",
            org_id=org_id,
            reason=reason,
            exc_info=True,
        )
        return False
    rows.update(
        sync_state=DiscordServerManagement.SyncState.QUEUED,
        sync_requested_at=timezone.now(),
    )
    log.info(
        "dsm_sync_enqueued",
        system="discord",
        subsystem="server_management",
        org_id=org_id,
        reason=reason,
    )
    return True


def enqueue_on_commit(org_ids: Iterable[int], reason: str) -> None:
    ids = sorted(set(org_ids))
    if not ids:
        return

    def run() -> None:
        for org_id in ids:
            enqueue_management_sync(org_id, reason)

    transaction.on_commit(run)


def managed_org_ids_for_user(user_id: int) -> list[int]:
    return list(
        Organization.objects.nocache()
        .filter(org_staff_q(user_id), discord_management__state__in=_SYNCING_STATES)
        .values_list("pk", flat=True)
    )
