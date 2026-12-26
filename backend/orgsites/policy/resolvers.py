"""Find the organization that owns an id."""

from typing import Final

from orgsites.policy.rules import Lookup, Resolver


def _find_org(look: Lookup) -> int | None:
    return int(look.raw) if look.raw.isdecimal() else None


ORG: Final = Resolver("ORG", _find_org)
