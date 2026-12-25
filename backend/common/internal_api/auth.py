"""Internal service authentication for celery workers and Discord bot.

External processes communicate with Django via HTTP instead of accessing the
database directly. Authentication uses a shared secret token passed in the
X-Internal-Token header, compared with hmac.compare_digest() for timing safety.

Security layers:
- Timing-safe token comparison (hmac.compare_digest)
- IP whitelist (INTERNAL_SERVICE_ALLOWED_IPS, defaults to Docker networks + localhost)
- X-Forwarded-For is read only from trusted proxies (INTERNAL_SERVICE_TRUSTED_PROXIES),
  right to left, so a client cannot choose the address the whitelist sees
- is_staff=False: internal token must NOT grant access to staff-only endpoints
- pk=-1: sentinel that never matches real user PKs in DRF serializers
- Failed auth attempts are logged for monitoring
"""

import hmac
import ipaddress

from django.conf import settings
from django.http import HttpRequest
from rest_framework.authentication import BaseAuthentication
from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from telemetry.logging import get_logger

log = get_logger(__name__)

# Default allowed IPs: localhost + Docker bridge networks
DEFAULT_ALLOWED_IPS = [
    "127.0.0.1",
    "::1",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
]

# Proxies whose X-Forwarded-For is trusted: nginx (Docker) and Traefik (k8s pods)
DEFAULT_TRUSTED_PROXIES = DEFAULT_ALLOWED_IPS


def _ip_in_allowlist(ip: str, allowed: list[str]) -> bool:
    """Check if IP matches any entry in the allowlist (supports CIDR)."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    candidates: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = [addr]
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        candidates.append(addr.ipv4_mapped)

    for entry in allowed:
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            continue
        if any(candidate in network for candidate in candidates):
            return True
    return False


def _get_client_ip(request: HttpRequest) -> str:
    """Return the first address, from the right, that no trusted proxy added.

    Proxies append the peer they saw to X-Forwarded-For, so everything left of
    the last trusted hop is client-supplied and ignored. If every hop is
    trusted, the right-most one is used: entries further left were not
    appended by our own peer.
    """
    remote = request.META.get("REMOTE_ADDR", "")
    trusted = getattr(settings, "INTERNAL_SERVICE_TRUSTED_PROXIES", None)
    if trusted is None:
        trusted = DEFAULT_TRUSTED_PROXIES
    if not _ip_in_allowlist(remote, trusted):
        return remote

    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
    if not hops:
        return remote
    for hop in reversed(hops):
        if not _ip_in_allowlist(hop, trusted):
            return hop
    return hops[-1]


class InternalServiceUser:
    """Sentinel user for authenticated internal service requests."""

    is_authenticated = True
    is_anonymous = False
    is_active = True
    is_staff = False
    is_superuser = False
    pk = -1
    username = "_internal_service"

    def __str__(self) -> str:
        return self.username


class InternalServiceAuth(BaseAuthentication):
    """Authenticate via X-Internal-Token header + IP whitelist."""

    def authenticate(
        self, request: Request
    ) -> tuple["InternalServiceUser", None] | None:
        token = (
            request.headers.get("X-Internal-Token")
            or request.META.get("HTTP_X_INTERNAL_TOKEN")
            or ""
        )
        expected = getattr(settings, "INTERNAL_SERVICE_TOKEN", "")
        if not expected or not token:
            return None

        # IP whitelist check
        allowed_ips = (
            getattr(settings, "INTERNAL_SERVICE_ALLOWED_IPS", None)
            or DEFAULT_ALLOWED_IPS
        )
        client_ip = _get_client_ip(request)
        if not _ip_in_allowlist(client_ip, allowed_ips):
            log.warning(
                "internal_auth_rejected",
                system="auth",
                subsystem="internal",
                reason="ip_not_allowed",
                client_ip=client_ip,
            )
            return None

        # Token comparison (timing-safe)
        if hmac.compare_digest(token, expected):
            return (InternalServiceUser(), None)

        log.warning(
            "internal_auth_failed",
            system="auth",
            subsystem="internal",
            reason="invalid_token",
            client_ip=client_ip,
        )
        return None


class IsInternalService(BasePermission):
    """Allow only authenticated internal service requests."""

    def has_permission(self, request: Request, view: object) -> bool:
        return isinstance(request.user, InternalServiceUser)
