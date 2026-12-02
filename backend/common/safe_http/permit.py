from dataclasses import dataclass
from typing import Final, Literal
from urllib.parse import urlsplit

from common.safe_http.origin import InvalidOriginError, canonical_origin
from common.safe_http.tls import SafeHttpError

PermitPurpose = Literal["org_connection", "consent_challenge"]
CHALLENGE_PATH: Final = "/.well-known/draftforge/consent"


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
    if permit.purpose == "consent_challenge" and urlsplit(url).path != CHALLENGE_PATH:
        raise PermitMismatch
