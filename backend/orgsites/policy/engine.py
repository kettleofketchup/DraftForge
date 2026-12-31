"""Checks a request on an organization's site before its view runs."""

import json
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any
from uuid import UUID

from django.http import HttpRequest, HttpResponse, QueryDict

from orgsites.hosts import Site
from orgsites.policy import route_policies
from orgsites.policy.inputs import (
    ForeignId,
    UndeclaredField,
    check_id,
    check_input,
    is_id_like,
)
from orgsites.policy.rules import (
    PLAIN_KWARGS,
    Forced,
    Lookup,
    Resolver,
    Served,
)
from orgsites.refusals import not_on_this_site, refuse
from telemetry.logging import get_logger

log = get_logger(__name__)


class _BadBody(Exception):
    pass


class _UnsupportedBody(Exception):
    pass


def enforce(
    request: HttpRequest,
    view_func: Callable[..., Any],
    view_args: tuple[Any, ...],
    view_kwargs: Mapping[str, Any],
    site: Site,
) -> HttpResponse | None:
    """The refusal, or None when the view may run. Unknown means refused."""
    if view_args or "format" in view_kwargs:
        return not_on_this_site(request)
    rules = route_policies().get(request.resolver_match.route, {})
    lookup = Lookup(request, site.organization_id, "", view_kwargs, {})
    try:
        if request.method == "OPTIONS":
            return _enforce_options(view_func, rules, lookup)
        rule = rules.get("GET" if request.method == "HEAD" else request.method)
        if not isinstance(rule, Served):
            return not_on_this_site(request)
        _check_path(rule, lookup)
        _check_query(rule, lookup)
        return _check_body(rule, lookup)
    except ForeignId:
        return not_on_this_site(request)
    except UndeclaredField as exc:
        return refuse(
            request,
            "undeclared_field",
            "This site can't accept a field in this request.",
            400,
            {"field": exc.name[:100]},
        )
    except _UnsupportedBody:
        return refuse(
            request, "unsupported_media_type", "Send this request as JSON.", 415
        )
    except (_BadBody, RecursionError):
        return refuse(request, "invalid_body", "This request can't be read.", 400)


def _enforce_options(
    view_func: Callable[..., Any], rules: Mapping[str, Any], lookup: Lookup
) -> HttpResponse | None:
    request = lookup.request
    served = [rule for rule in rules.values() if isinstance(rule, Served)]
    # A plain function would run its normal body, unfiltered.
    is_class_based = hasattr(view_func, "cls") or hasattr(view_func, "view_class")
    if not served or not is_class_based:
        return not_on_this_site(request)
    for rule in served:
        _check_path(rule, lookup)
    if request.body:
        raise _UnsupportedBody
    _set_query(request, QueryDict(mutable=True))
    return None


def _check_path(rule: Served, lookup: Lookup) -> None:
    route = lookup.request.resolver_match.route
    for name in rule.path.keys() | lookup.kwargs.keys():
        declared = rule.path.get(name)
        if isinstance(declared, Resolver):
            check_id(lookup.kwargs.get(name), declared, lookup)
        elif declared is None and (route, name) in PLAIN_KWARGS:
            if _reads_as_id(lookup.kwargs[name]):
                raise ForeignId
        elif declared is None and (
            isinstance(lookup.kwargs[name], int | UUID) or is_id_like(name)
        ):
            log.error(
                "org_site_undeclared_kwarg",
                system="org",
                subsystem="site",
                route=route,
                method=lookup.request.method,
                kwarg=name,
            )
            raise ForeignId


def _reads_as_id(value: Any) -> bool:
    for kind in (int, UUID):
        try:
            kind(str(value))
        except ValueError:
            continue
        return True
    return False


def _check_query(rule: Served, lookup: Lookup) -> None:
    request = lookup.request
    query = request.GET.copy()
    site_params = rule.site_params if isinstance(rule, Forced) else frozenset()
    replaced = rule.drop | site_params
    for name in replaced:
        query.pop(name, None)
    check_input(dict(query.lists()), rule.query, lookup)
    if site_params or replaced & request.GET.keys():
        for name in sorted(site_params):
            query[name] = str(lookup.organization_id)
        _set_query(request, query)


def _set_query(request: HttpRequest, query: QueryDict) -> None:
    request.META["QUERY_STRING"] = query.urlencode()
    query._mutable = False
    request.GET = query


def _check_body(rule: Served, lookup: Lookup) -> HttpResponse | None:
    request = lookup.request
    if request.content_type == "multipart/form-data":
        if request.method != "POST" or rule.multipart is None:
            raise _UnsupportedBody
        if (response := rule.multipart(request)) is not None:
            return response
        for name in request.FILES:
            if name in rule.body or is_id_like(name):
                raise UndeclaredField(name)
        body: Any = dict(request.POST.lists())
    else:
        body = _read_json(request)
    fields = body if isinstance(body, dict) else {}
    check_input(body, rule.body, replace(lookup, body=fields), opaque=rule.opaque)
    return None


def _read_json(request: HttpRequest) -> Any:
    raw = request.body
    if not raw:
        return {}
    charset = (request.content_params or {}).get("charset", "utf-8")
    if request.content_type != "application/json" or charset.lower() != "utf-8":
        raise _UnsupportedBody
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise _BadBody from exc
