from uuid import UUID, uuid4

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from common.safe_http.origin import canonical_origin
from org.api_connections.authority import assert_connection_authority, denial_code
from org.api_connections.types import (
    ALL_DELIVERABLE,
    DmDeliveryConfig,
    DmDeliveryPayload,
    DmOutcomeRecord,
)
from org.models import OrgApiConnection, OrgApiDmDelivery, OrgUser
from telemetry.logging import get_logger

log = get_logger(__name__)

SNAPSHOT_KEYS = frozenset(
    {
        "kind",
        "status",
        "attempt",
        "created_at",
        "sent_at",
        "finished_at",
        "error_code",
        "has_components",
        "discord_user_id",
        "subject",
    }
)
TERMINAL_STATUSES = frozenset(
    {
        "sent",
        "unknown",
        "failed",
        "skipped_test_mode",
        "skipped_no_discord",
        "skipped_disabled",
    }
)
UNSENT_STATES = ("pending", "retry", "paused")


def build_dm_payload(
    outcome: DmOutcomeRecord,
    *,
    connection: OrgApiConnection,
    org_user: OrgUser,
    delivery_id: UUID,
) -> DmDeliveryPayload:
    snapshot = outcome.snapshot
    if set(snapshot) != SNAPSHOT_KEYS:
        raise ValueError("invalid DM outcome snapshot fields")
    if snapshot["status"] != outcome.status or snapshot["attempt"] != outcome.attempt:
        raise ValueError("inconsistent DM outcome snapshot")
    return DmDeliveryPayload.model_validate(
        {
            "delivery_id": delivery_id,
            "organization_id": connection.organization_id,
            "dm": {
                "ledger_id": outcome.dm_id,
                "sequence": outcome.sequence,
                **{
                    key: snapshot[key]
                    for key in SNAPSHOT_KEYS - {"discord_user_id", "subject"}
                },
            },
            "recipient": {
                "org_user_id": org_user.pk,
                "discord_id": snapshot["discord_user_id"],
            },
            "subject": snapshot["subject"],
        }
    )


def enqueue_outcome(outcome: DmOutcomeRecord) -> int:
    if outcome.snapshot.get("kind") not in ALL_DELIVERABLE:
        return 0
    if outcome.status not in TERMINAL_STATUSES:
        return 0
    if (
        outcome.verified_organization_id is None
        or outcome.verified_recipient_id is None
    ):
        log.info(
            "api_connection_dm_unverified",
            system="org",
            subsystem="api_connections",
            ledger_id=outcome.dm_id,
            reason="organization_unverified"
            if outcome.verified_organization_id is None
            else "recipient_unverified",
        )
        return 0
    inserted = 0
    with transaction.atomic():
        connections = list(
            OrgApiConnection.objects.filter(
                organization_id=outcome.verified_organization_id,
                enabled=True,
                dm_delivery_enabled=True,
                archived_at__isnull=True,
                dm_delivery_enabled_at__lte=outcome.recorded_at,
            ).order_by("pk")
        )
        if not connections:
            return 0
        member = (
            OrgUser.objects.nocache()
            .filter(
                user_id=outcome.verified_recipient_id,
                organization_id=outcome.verified_organization_id,
            )
            .first()
        )
        if member is None:
            return 0
        for connection in connections:
            config = DmDeliveryConfig.model_validate(connection.dm_delivery_config)
            if outcome.snapshot["kind"] not in config.kinds:
                continue
            if not config.include_unsent and outcome.status not in ("sent", "unknown"):
                continue
            try:
                assert_connection_authority(connection, direction="dm_delivery")
            except PermissionDenied as denied:
                log.info(
                    "api_connection_dm_enqueue_rejected",
                    system="org",
                    subsystem="api_connections",
                    ledger_id=outcome.dm_id,
                    connection_id=connection.pk,
                    reason=denial_code(denied),
                )
                continue
            delivery_id = uuid4()
            payload = build_dm_payload(
                outcome,
                connection=connection,
                org_user=member,
                delivery_id=delivery_id,
            )
            _, created = OrgApiDmDelivery.objects.get_or_create(
                connection=connection,
                dm_id=outcome.dm_id,
                sequence=outcome.sequence,
                defaults={
                    "org_user": member,
                    "outcome_id": outcome.pk,
                    "dm_status": outcome.status,
                    "delivery_id": delivery_id,
                    "payload": payload.model_dump(mode="json"),
                    "config_version": connection.config_version,
                    "destination_origin": canonical_origin(
                        connection.outbound_base_url
                    ),
                },
            )
            if created:
                OrgApiDmDelivery.objects.filter(
                    connection=connection,
                    dm_id=outcome.dm_id,
                    sequence__lt=outcome.sequence,
                    state__in=UNSENT_STATES,
                ).update(
                    state="superseded",
                    last_reason="superseded",
                    lease_token=None,
                    lease_expires_at=None,
                    updated_at=timezone.now(),
                )
                inserted += 1
    return inserted


def on_dm_outcome(
    sender: object,
    *,
    row: object,
    outcome: DmOutcomeRecord,
    **kwargs: object,
) -> None:
    try:
        with transaction.atomic():
            enqueue_outcome(outcome)
    except Exception as error:
        log.error(
            "api_connection_dm_enqueue_failed",
            system="org",
            subsystem="api_connections",
            ledger_id=outcome.dm_id,
            error_code=type(error).__name__,
        )
