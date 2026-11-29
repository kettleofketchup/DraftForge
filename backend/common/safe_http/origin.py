import ipaddress
import re
from urllib.parse import urlsplit


class InvalidOriginError(ValueError):
    code = "invalid_origin"

    def __init__(self) -> None:
        super().__init__(self.code)


def canonical_origin(url: str) -> str:
    try:
        if (
            not isinstance(url, str)
            or any(ord(c) <= 32 or ord(c) == 127 for c in url)
            or "\\" in url
        ):
            raise ValueError
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.fragment
        ):
            raise ValueError
        host = parts.hostname.encode("idna").decode("ascii").lower()
        if "%" in host:
            raise ValueError
        if ":" in host:
            host = f"[{ipaddress.IPv6Address(host).compressed}]"
        elif (
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host)
            or any(
                not label
                or len(label) > 63
                or label.startswith("-")
                or label.endswith("-")
                for label in host.split(".")
            )
            or len(host) > 253
        ):
            raise ValueError
        port = parts.port if parts.port is not None else 443
        if not 1 <= port <= 65535 or parts.netloc.endswith(":"):
            raise ValueError
        return f"https://{host}:{port}"
    except (ValueError, UnicodeError):
        raise InvalidOriginError from None
