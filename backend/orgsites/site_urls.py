from urllib.parse import urlsplit

from django.conf import settings


def canonical_hosts() -> frozenset[str]:
    """Hosts that show the full site, never an organization's."""
    hosts = {
        host.lower()
        for host in settings.ALLOWED_HOSTS
        if host != "*" and not host.startswith(".")
    }
    base = settings.ORG_SITE_BASE_DOMAIN
    if base:
        hosts |= {base, f"www.{base}"}
    return frozenset(hosts)


def site_root_url(label: str) -> str:
    site = urlsplit(settings.SITE_URL)
    port = f":{site.port}" if site.port else ""
    return f"{site.scheme}://{label}.{settings.ORG_SITE_BASE_DOMAIN}{port}/"


def canonical_url(path: str = "/") -> str:
    return settings.SITE_URL.rstrip("/") + path
