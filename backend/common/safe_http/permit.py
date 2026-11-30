from dataclasses import dataclass
from typing import Literal

from common.safe_http.origin import InvalidOriginError, canonical_origin
from common.safe_http.tls import SafeHttpError

PermitPurpose = Literal["org_connection", "consent_challenge"]


@dataclass(frozen=True, slots=True)
class OutboundPermit:
    origin: str
    purpose: PermitPurpose
    connection_id: int


class PermitMismatch(SafeHttpError):
    def __init__(self) -> None:
        super().__init__("permit_mismatch")


def check_permit(permit: object, url: str) -> None:
    """Raise PermitMismatch unless ``permit`` authorizes the origin of ``url``."""
    if not isinstance(permit, OutboundPermit):
        raise PermitMismatch
    try:
        origin = canonical_origin(url)
    except InvalidOriginError:
        raise PermitMismatch from None
    if permit.origin != origin:
        raise PermitMismatch
