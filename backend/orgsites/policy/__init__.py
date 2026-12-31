"""Which routes an organization's site serves. Anything not listed is refused."""

from collections.abc import Iterable, Mapping
from functools import cache

from orgsites.policy import site
from orgsites.policy.rules import RoutePolicies, Rule


def merge_policies(tables: Iterable[RoutePolicies]) -> dict[str, dict[str, Rule]]:
    merged: dict[str, dict[str, Rule]] = {}
    for table in tables:
        for route, rules in table.items():
            if route in merged:
                raise ValueError(f"Two policy modules list the route {route}")
            merged[route] = {}
            for methods, rule in rules.items():
                for method in methods.split():
                    if method in merged[route]:
                        raise ValueError(f"{route} has two rules for {method}")
                    merged[route][method] = rule
    return merged


@cache
def route_policies() -> Mapping[str, Mapping[str, Rule]]:
    return merge_policies([site.POLICY])
