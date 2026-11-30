from django.db import transaction

from app.models import CustomUser
from common.safe_http.origin import canonical_origin
from common.safe_http.permit import OutboundPermit
from org.api_connections.authority import assert_connection_authority
from org.api_connections.consent_types import Capability
from org.models import OrgApiConnection


@transaction.atomic
def permit_for(
    connection: OrgApiConnection,
    direction: Capability,
    requester: CustomUser | None = None,
    testing: bool = False,
) -> OutboundPermit:
    current = OrgApiConnection.objects.select_for_update().get(pk=connection.pk)
    assert_connection_authority(
        current, direction=direction, requester=requester, testing=testing
    )
    return OutboundPermit(
        origin=canonical_origin(current.outbound_base_url),
        purpose="org_connection",
        connection_id=current.pk,
    )
