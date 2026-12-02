import contextvars
import ipaddress
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager

import dns.exception
import dns.resolver
from urllib3 import HTTPSConnectionPool, Timeout
from urllib3.connection import HTTPSConnection


class SafeHttpError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


_EMBEDDED_V4 = tuple(
    ipaddress.ip_network(prefix)
    for prefix in (
        "::/96",
        "::ffff:0:0/96",
        "2002::/16",
        "2001::/32",
        "64:ff9b::/96",
        "64:ff9b:1::/48",
    )
)
MAX_ANSWERS = 64
# None trusts the system store, as ssl.create_default_context() does.
CA_CERTS: str | None = None
_URLLIB3_LOGGERS = (
    "urllib3.connection",
    "urllib3.connectionpool",
    "urllib3.response",
    "urllib3.util.retry",
)
_quiet: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "safe_http_quiet", default=False
)


class _QuietFilter(logging.Filter):
    # urllib3 logs the request target, query credentials included.
    def filter(self, record: logging.LogRecord) -> bool:
        return not _quiet.get()


_QUIET_FILTER = _QuietFilter()
for _name in _URLLIB3_LOGGERS:
    logging.getLogger(_name).addFilter(_QUIET_FILTER)  # noqa: TID251 third-party stdlib loggers


@contextmanager
def quiet_urllib3() -> Iterator[None]:
    token = _quiet.set(True)
    try:
        yield
    finally:
        _quiet.reset(token)


def remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise SafeHttpError("deadline_exceeded")
    return seconds


def public_address(value: str) -> str:
    try:
        address = ipaddress.ip_address(value)
        if (
            not address.is_global
            or address.is_reserved
            or address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_unspecified
            or (address.version == 6 and any(address in net for net in _EMBEDDED_V4))
        ):
            raise ValueError
        return str(address)
    except ValueError:
        raise SafeHttpError("unsafe_address") from None


def _resolve(host: str, deadline: float) -> tuple[str, ...]:
    remaining(deadline)
    try:
        return (str(ipaddress.ip_address(host)),)
    except ValueError:
        pass
    answers: list[str] = []
    try:
        resolver = dns.resolver.Resolver(configure=True)
        for rdtype in ("A", "AAAA"):
            answer = resolver.resolve(
                host,
                rdtype,
                lifetime=remaining(deadline),
                search=False,
                raise_on_no_answer=False,
            )
            answers.extend(str(record.address) for record in answer)
    except dns.exception.Timeout:
        raise SafeHttpError("deadline_exceeded") from None
    except dns.exception.DNSException:
        raise SafeHttpError("dns_failed") from None
    if not 0 < len(answers) <= MAX_ANSWERS:
        raise SafeHttpError("dns_failed")
    remaining(deadline)
    return tuple(answers)


def public_answers(host: str, deadline: float) -> frozenset[str]:
    return frozenset(public_address(answer) for answer in _resolve(host, deadline))


def pinned_address(host: str, deadline: float) -> str:
    """Every answer must be public; one validated address is dialled, never the name."""
    return sorted(public_answers(host, deadline))[0]


class _QuietHTTPSConnection(HTTPSConnection):
    # http.client prints the request line, query included, when debuglevel > 0.
    debuglevel = 0


class _PinnedPool(HTTPSConnectionPool):
    ConnectionCls = _QuietHTTPSConnection


def pinned_pool(host: str, deadline: float) -> HTTPSConnectionPool:
    """One connection to a validated IP; TLS SNI and certificate checks use host."""
    address = pinned_address(host, deadline)
    seconds = remaining(deadline)
    return _PinnedPool(
        host=address,
        port=443,
        timeout=Timeout(connect=seconds, read=seconds),
        maxsize=1,
        block=True,
        retries=False,
        cert_reqs="CERT_REQUIRED",
        ca_certs=CA_CERTS,
        assert_hostname=host,
        server_hostname=host,
    )
