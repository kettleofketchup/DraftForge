from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from app.models import CustomUser
from common.safe_http.origin import InvalidOriginError, canonical_origin
from org.api_connections.audit import audit_connection
from org.api_connections.authority import (
    ConnectionAuthorityLost,
    assert_connection_authority,
)
from org.api_connections.mutations import lock_memberships
from org.api_connections.pull import connection_config
from org.api_connections.recovery import RESUME_LIMIT, _admin, _lock, _recoverable
from org.api_connections.runs import lock_organization
from org.models import OrgApiConnection, OrgApiDmDelivery

State = OrgApiDmDelivery.State


def resume_dm_deliveries(
    connection: OrgApiConnection,
    *,
    actor: CustomUser,
    expected_version: int,
    rebind_origin: bool = False,
) -> int:
    _admin(connection, actor)
    try:
        with transaction.atomic():
            lock_organization(connection.organization_id)
            current = _lock(connection, expected_version)
            assert_connection_authority(current, direction="dm_delivery")
            config = connection_config(current).dm_delivery_config
            try:
                origin = canonical_origin(current.outbound_base_url)
            except InvalidOriginError:
                return 0
            recoverable = _recoverable(current)
            if rebind_origin:
                recoverable |= Q(last_reason="origin_changed")
            candidates = OrgApiDmDelivery.objects.filter(
                connection=current, state=State.PAUSED
            ).filter(recoverable)
            if not rebind_origin:
                candidates = candidates.filter(destination_origin=origin)
            selected = list(candidates.order_by("pk")[:RESUME_LIMIT])
            members = {
                member.pk: member
                for member in lock_memberships(
                    [
                        row.org_user_id
                        for row in selected
                        if row.org_user_id is not None
                    ],
                    required=False,
                )
            }
            rows = list(
                candidates.select_for_update()
                .filter(pk__in=[row.pk for row in selected])
                .order_by("pk")
            )
            resumed = 0
            rebound = False
            now = timezone.now()
            for row in rows:
                member = members.get(row.org_user_id)
                if member is None or member.organization_id != current.organization_id:
                    row.state, row.last_reason = State.CANCELED, "membership_removed"
                elif row.payload.get("dm", {}).get("kind") not in config.kinds or (
                    not config.include_unsent
                    and row.dm_status not in ("sent", "unknown")
                ):
                    row.state, row.last_reason = State.CANCELED, "no_longer_selected"
                else:
                    rebound |= row.destination_origin != origin
                    row.destination_origin = origin
                    row.config_version = current.config_version
                    row.state, row.last_reason = State.RETRY, ""
                    row.attempts = 0
                    row.due_at = now
                    resumed += 1
                row.lease_token = None
                row.lease_expires_at = None
                row.save(
                    update_fields=[
                        "state",
                        "last_reason",
                        "destination_origin",
                        "config_version",
                        "attempts",
                        "due_at",
                        "lease_token",
                        "lease_expires_at",
                        "updated_at",
                    ]
                )
            audit_connection(
                current,
                actor=actor,
                action="rebind_dm_deliveries" if rebound else "resume_dm_deliveries",
                fields=["destination_origin"] if rebound else [],
            )
    except ConnectionAuthorityLost as lost:
        lost.cleanup()
        raise
    return resumed
