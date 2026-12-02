"""Enqueue DF-role syncs when an org roster changes."""

from collections.abc import Iterable
from typing import Any

from django.core.cache import cache
from django.db import transaction
from django.db.models import F, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from discordbot.models_server_management import DiscordServerManagement
from discordbot.server_management.constants import PENDING_TTL_S, pending_key
from discordbot.server_management.tasks import (
    revoke_discord_role,
    sync_org_discord_management,
)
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


def publish_task(task: Any, args: list[Any], countdown: int) -> None:
    celery_app = task.app
    transport = dict(celery_app.conf.broker_transport_options or {})
    transport.update(
        socket_connect_timeout=_BROKER_TIMEOUT_S, socket_timeout=_BROKER_TIMEOUT_S
    )
    with celery_app.connection_for_write(
        connect_timeout=_BROKER_TIMEOUT_S, transport_options=transport
    ) as conn:
        task.apply_async(args=args, countdown=countdown, retry=False, connection=conn)


def _publish(org_id: int, reason: str) -> None:
    publish_task(sync_org_discord_management, [org_id, reason], SYNC_COUNTDOWN_S)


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


def roster_guard_active(org_id: int) -> bool:
    return DiscordServerManagement.objects.filter(
        organization_id=org_id, state__in=_SYNCING_STATES
    ).exists()


def enqueue_revocations_on_commit(revocation_ids: Iterable[int]) -> None:
    ids = sorted(set(revocation_ids))
    if not ids:
        return

    def run() -> None:
        for revocation_id in ids:
            try:
                publish_task(revoke_discord_role, [revocation_id], SYNC_COUNTDOWN_S)
            except Exception:
                log.warning(
                    "dsm_revocation_enqueue_failed",
                    system="discord",
                    subsystem="server_management",
                    revocation_id=revocation_id,
                    exc_info=True,
                )

    transaction.on_commit(run)


def management_state(org_id: int) -> str:
    state = (
        DiscordServerManagement.objects.filter(organization_id=org_id)
        .values_list("state", flat=True)
        .first()
    )
    return state or DiscordServerManagement.State.DISABLED


def management_states(org_ids: Iterable[int]) -> dict[int, str]:
    return dict(
        Organization.objects.nocache()
        .filter(pk__in=list(org_ids))
        .annotate(
            management_state=Coalesce(
                "discord_management__state",
                Value(DiscordServerManagement.State.DISABLED),
            )
        )
        .values_list("pk", "management_state")
    )
