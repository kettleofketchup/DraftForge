from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Final

from asgiref.sync import iscoroutinefunction, markcoroutinefunction, sync_to_async
from django.conf import settings
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseRedirect,
    JsonResponse,
)

from common.site_scope import site_organization_id, site_scope
from orgsites.hosts import (
    CANONICAL_SITE,
    Site,
    SiteKind,
    is_under_base,
    normalize_host,
    resolve_site,
    site_canonical_url,
    site_replacement_url,
)
from telemetry.logging import get_logger

log = get_logger(__name__)

SITE_HOST_HEADER: Final = "X-DF-Site-Host"
INTERNAL_HOST: Final = "backend"
SITE_ROUTE: Final = "api/site/"
API_ROOTS: Final = ("/api", "/discord")


def requested_hostname(request: HttpRequest) -> str:
    """The hostname the visitor used. Only internal callers may name another one."""
    if not settings.ORG_SITE_BASE_DOMAIN:
        return ""
    hostname = normalize_host(request.get_host())
    if hostname == INTERNAL_HOST:
        named = request.headers.get(SITE_HOST_HEADER)
        if named:
            return normalize_host(named)
    return hostname


def _is_api_path(path: str) -> bool:
    return any(path == root or path.startswith(f"{root}/") for root in API_ROOTS)


def _refuse(
    request: HttpRequest,
    code: str,
    detail: str,
    extra: Mapping[str, str | None] | None = None,
) -> HttpResponse:
    match = request.resolver_match
    log.info(
        "org_site_refused",
        system="org",
        subsystem="site",
        route=match.route if match else request.path,
        reason=code,
        method=request.method,
        org_id=request.org_site.organization_id,
    )
    return JsonResponse({"detail": detail, "code": code, **(extra or {})}, status=404)


def _not_on_this_site(request: HttpRequest) -> HttpResponse:
    return _refuse(request, "not_on_this_site", "Not found.")


def _answer_dead_host(request: HttpRequest, site: Site) -> HttpResponse | None:
    if request.method == "GET" and request.path_info == f"/{SITE_ROUTE}":
        return None
    canonical = site_canonical_url(site)
    replacement = site_replacement_url(site)
    if request.method in ("GET", "HEAD") and not _is_api_path(request.path_info):
        if replacement:
            return HttpResponseRedirect(
                replacement.rstrip("/") + request.get_full_path()
            )
        return HttpResponseRedirect(canonical)
    return _refuse(
        request,
        "org_site_unavailable",
        "This address is not in use.",
        extra={"canonical_url": canonical, "replacement_url": replacement},
    )


class OrgSiteMiddleware:
    """Resolves the host to a site and refuses what an organization's site doesn't serve."""

    sync_capable = True
    async_capable = True

    def __init__(
        self,
        get_response: Callable[[HttpRequest], HttpResponse]
        | Callable[[HttpRequest], Awaitable[HttpResponse]],
    ) -> None:
        self.get_response = get_response
        self.is_async = iscoroutinefunction(get_response)
        if self.is_async:
            markcoroutinefunction(self)

    def __call__(self, request: HttpRequest) -> Any:
        if self.is_async:
            return self.__acall__(request)
        hostname = requested_hostname(request)
        early = self._begin(request, resolve_site(hostname))
        if early is not None:
            return early
        with site_scope(site_organization_id(request)):
            response = self.get_response(request)
        return self._finish(request, response)

    async def __acall__(self, request: HttpRequest) -> HttpResponse:
        hostname = requested_hostname(request)
        site = CANONICAL_SITE
        if is_under_base(hostname):
            site = await sync_to_async(resolve_site, thread_sensitive=True)(hostname)
        early = self._begin(request, site)
        if early is not None:
            return early
        with site_scope(site_organization_id(request)):
            response = await self.get_response(request)
        return self._finish(request, response)

    @staticmethod
    def _begin(request: HttpRequest, site: Site) -> HttpResponse | None:
        request.org_site = site
        if site.kind is SiteKind.DEAD:
            return _answer_dead_host(request, site)
        return None

    @staticmethod
    def _finish(request: HttpRequest, response: HttpResponse) -> HttpResponse:
        # A URL that matches no route never reaches process_view.
        if (
            request.org_site.kind is SiteKind.ORG
            and request.resolver_match is None
            and response.status_code == 404
        ):
            return _not_on_this_site(request)
        return response

    def process_view(
        self,
        request: HttpRequest,
        view_func: Callable[..., Any],
        view_args: tuple[Any, ...],
        view_kwargs: dict[str, Any],
    ) -> HttpResponse | None:
        if (
            request.org_site.kind is SiteKind.CANONICAL
            or request.resolver_match.route == SITE_ROUTE
        ):
            return None
        return _not_on_this_site(request)
