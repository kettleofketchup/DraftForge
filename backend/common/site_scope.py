"""Which organization's site a request is for, readable by every app.

`orgsites.middleware` sets both values. Outside an organization's site both are None.
Never use the context variable for queries or permissions, or inside a cached
closure whose key doesn't name the site.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from django.http import HttpRequest
from rest_framework.request import Request

_organization_id: ContextVar[int | None] = ContextVar(
    "site_organization_id", default=None
)


def site_organization_id(request: HttpRequest | Request) -> int | None:
    site = getattr(request, "org_site", None)
    if site is None or site.kind != "org":
        return None
    return site.organization_id


def current_site_organization_id() -> int | None:
    return _organization_id.get()


@contextmanager
def site_scope(organization_id: int | None) -> Iterator[None]:
    token = _organization_id.set(organization_id)
    try:
        yield
    finally:
        _organization_id.reset(token)
