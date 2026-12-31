from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, Final

from cacheops.signals import cache_read
from django.test import (
    AsyncClient,
    Client,
    TestCase,
    TransactionTestCase,
    override_settings,
)

from org.feature_keys import FeatureKey
from org.features import set_org_feature
from org.models import Organization
from orgsites.services import set_label
from tests.cache import flush_run_cache

BASE: Final = "df.test"
SITE_SETTINGS: Final[dict[str, object]] = {
    "ORG_SITE_BASE_DOMAIN": BASE,
    "SITE_URL": f"https://{BASE}:11443",
    "ALLOWED_HOSTS": ["testserver", "backend", BASE, f"www.{BASE}", f".{BASE}"],
}

CachedCalls = list[tuple[Callable[..., object] | None, bool]]


def site_host(label: str) -> str:
    return f"{label}.{BASE}"


class AsyncHostClient(AsyncClient):
    """AsyncClient always sends its own Host header; this one sends only `host`."""

    def __init__(self, host: str, **defaults: Any) -> None:
        super().__init__(**defaults)
        self.host = host

    def _base_scope(self, **request: Any) -> dict[str, Any]:
        scope = super()._base_scope(**request)
        others = [pair for pair in scope["headers"] if pair[0] != b"host"]
        return {**scope, "headers": [(b"host", self.host.encode()), *others]}


class OrgSiteMixin:
    org_a: Organization
    org_b: Organization

    def create_orgs(self) -> None:
        self.org_a = Organization.objects.create(name="Riverside Dota")
        self.org_b = Organization.objects.create(name="Hillcrest League")
        set_org_feature(self.org_a, FeatureKey.SUBDOMAIN, enabled=True, actor=None)
        set_label(self.org_a, "riverside", actor=None)

    def on_site(self, label: str) -> Client:
        return Client(headers={"host": site_host(label)})

    def on_site_async(self, label: str) -> AsyncHostClient:
        return AsyncHostClient(site_host(label))

    def on_canonical(self) -> Client:
        return Client(headers={"host": BASE})


@override_settings(**SITE_SETTINGS)
class OrgSiteTestCase(OrgSiteMixin, TestCase):
    def setUp(self) -> None:
        self.create_orgs()


@override_settings(**SITE_SETTINGS)
class OrgSiteCacheTestCase(OrgSiteMixin, TransactionTestCase):
    """For cache tests: cacheops skips its cache in a transaction that wrote."""

    def setUp(self) -> None:
        flush_run_cache()
        self.create_orgs()

    @contextmanager
    def cached_calls(self) -> Iterator[CachedCalls]:
        calls: CachedCalls = []

        def record(
            sender: type | None,
            func: Callable[..., object] | None = None,
            hit: bool = False,
            **kwargs: object,
        ) -> None:
            calls.append((func, hit))

        cache_read.connect(record)
        try:
            yield calls
        finally:
            cache_read.disconnect(record)
