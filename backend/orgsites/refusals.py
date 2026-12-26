from collections.abc import Mapping

from django.http import HttpRequest, HttpResponse, JsonResponse

from telemetry.logging import get_logger

log = get_logger(__name__)


def refuse(
    request: HttpRequest,
    code: str,
    detail: str,
    status: int = 404,
    extra: Mapping[str, str | None] | None = None,
) -> HttpResponse:
    match = request.resolver_match
    extra = extra or {}
    field = {"field": extra["field"]} if "field" in extra else {}
    log.info(
        "org_site_refused",
        system="org",
        subsystem="site",
        route=match.route if match else request.path,
        reason=code,
        method=request.method,
        org_id=request.org_site.organization_id,
        **field,
    )
    return JsonResponse({"detail": detail, "code": code, **extra}, status=status)


def not_on_this_site(request: HttpRequest) -> HttpResponse:
    return refuse(request, "not_on_this_site", "Not found.")
