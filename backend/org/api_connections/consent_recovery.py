from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from config.tasks_org_api_sync import org_api_consent_reconcile, org_api_sync_sweep
from org.api_connections.consent_types import Capability
from org.api_connections.promotion_stream import lock_org
from org.models import OrgApiConnection, OrgApiMmrDelivery, OrgApiPromotionAdoption
from org.models_promotion_sync import OutboxState, PromotionContactOutbox
from telemetry.logging import get_logger

log = get_logger(__name__)
CONSENT_REQUIRED = "destination_consent_required"


def schedule_consent_reconciliation(
    connection_id: int, capabilities: list[Capability]
) -> None:
    requested = list(capabilities)
    transaction.on_commit(
        lambda: org_api_consent_reconcile.delay(connection_id, requested), robust=True
    )


def reconcile_consent(
    connection_id: int, capabilities: list[Capability]
) -> dict[str, int]:
    # Consent imports the scheduler here; defer its authority cycle until execution.
    from org.api_connections.authority import assert_connection_authority
    from org.api_connections.consent import connection_origin

    released: dict[Capability, int] = {"mmr_push": 0, "promotion_push": 0}
    org_id = (
        OrgApiConnection.objects.filter(pk=connection_id)
        .values_list("organization_id", flat=True)
        .first()
    )
    if org_id is None:
        return released
    with transaction.atomic():
        lock_org(org_id)
        current = (
            OrgApiConnection.objects.select_for_update()
            .filter(pk=connection_id)
            .first()
        )
        if current is None:
            return released
        now = timezone.now()
        for capability in released:
            if capability not in capabilities:
                continue
            try:
                assert_connection_authority(current, direction=capability)
            except PermissionDenied:
                continue
            if capability == "mmr_push":
                released[capability] = OrgApiMmrDelivery.objects.filter(
                    connection=current,
                    state=OrgApiMmrDelivery.State.PAUSED,
                    last_reason=CONSENT_REQUIRED,
                    destination_origin=connection_origin(current),
                    org_user__isnull=False,
                ).update(
                    state=OrgApiMmrDelivery.State.RETRY,
                    due_at=now,
                    lease_token=None,
                    lease_expires_at=None,
                    last_reason="",
                    config_version=current.config_version,
                    updated_at=now,
                )
            elif OrgApiPromotionAdoption.objects.filter(
                organization_id=org_id, connection=current
            ).exists():
                released[capability] = PromotionContactOutbox.objects.filter(
                    organization_id=org_id,
                    connection=current,
                    state=OutboxState.PAUSED,
                    last_reason=CONSENT_REQUIRED,
                ).update(
                    state=OutboxState.PENDING,
                    due_at=now,
                    lease_token=None,
                    lease_expires_at=None,
                    last_reason="",
                    updated_at=now,
                )
        transaction.on_commit(lambda: org_api_sync_sweep.delay(), robust=True)
    log.info(
        "api_connection_consent_reconciled",
        system="org",
        subsystem="api_connections",
        org_id=org_id,
        connection_id=connection_id,
        released=released,
    )
    return released
