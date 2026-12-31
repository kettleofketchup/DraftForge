"""Finds and checks the ids in a request's query and body."""

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Final
from uuid import UUID

from orgsites.policy.rules import Declared, Field, Lookup, Resolver

ID_WORDS: Final = frozenset({"id", "ids", "pk", "pks", "gameid"})
ID_NOUNS: Final = frozenset(
    "org orgs organization organizations league leagues tournament tournaments "
    "event events series repeater repeaters signup signups seat seats team teams "
    "game games draft drafts herodraft herodrafts match matches suggestion "
    "suggestions survey surveys invitation invitations claim claims connection "
    "connections template templates user users member members captain captains "
    "player players".split()
)
# Names that sound like an id and aren't one.
NOT_IDS: Mapping[str, str] = {
    "people_per_team": "a count",
    "number_of_teams": "a count",
    "min_events": "a count",
    "has_repeater": "a yes or no filter",
    "rules_template": "the text of the rules",
    "by_connection": "counters per API connection, only in answers",
}
# Whole numbers that are no ids. Only the coverage test reads this.
PLAIN_NUMBERS: Mapping[str, str] = {
    "limit": "a page size",
    "requested_mmr": "a rating",
}
# Ids any route may take, because no organization owns what they name.
SHARED_UNCHECKED: Mapping[str, str] = {
    "user": "an account",
    "users": "accounts",
    "user_id": "an account",
    "user_ids": "accounts",
    "user_pk": "an account",
    "user_pks": "accounts",
    "steam_id": "a Steam account",
    "steam_account_id": "a Steam account",
    "discord_id": "a Discord account",
    "discord_user_id": "a Discord account",
}

_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+")
_ID = re.compile(
    r"[0-9]{1,20}|[0-9a-fA-F]{32}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
)


class UndeclaredField(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


class ForeignId(Exception):
    """An id that is missing, malformed or not the site's organization's."""


def name_words(name: str) -> list[str]:
    return [word.lower() for word in _WORD.findall(name.replace("IDs", "Ids"))]


def is_id_like(key: str) -> bool:
    if key in NOT_IDS:
        return False
    last = name_words(key)[-1:]
    return bool(last) and (last[0] in ID_WORDS or last[0] in ID_NOUNS)


def clean_id(value: object) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int | str | UUID):
        return None
    text = str(value)
    return text if _ID.fullmatch(text) else None


def check_id(value: object, resolver: Resolver, lookup: Lookup) -> None:
    raw = clean_id(value)
    if raw is None or not _is_own(raw, resolver, lookup):
        raise ForeignId


def check_input(
    value: Any,
    declared: Mapping[str, Declared],
    lookup: Lookup,
    *,
    opaque: Collection[str] = (),
) -> None:
    """Raises unless every id in `value` is declared and the site's own."""
    if not isinstance(value, dict) and not _holds_objects(value):
        raise UndeclaredField("")
    for name, rule in declared.items():
        required = isinstance(rule, Field) and rule.required
        if required and not _has(value, name.split(".")):
            raise ForeignId
    parents = {
        name[:end]
        for name in (*declared, *opaque)
        for end, char in enumerate(name)
        if char == "."
    }
    _Walk(declared, lookup, frozenset(opaque), frozenset(parents)).visit(value, "")


def _same_id(raw: str) -> str:
    return str(int(raw)) if len(raw) <= 20 else UUID(raw).hex


def _is_own(raw: str, resolver: Resolver, lookup: Lookup) -> bool:
    owner = resolver.find(replace(lookup, raw=raw))
    return owner is not None and owner == lookup.organization_id


def _holds_objects(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, dict) for item in value)


def _has(value: object, parts: list[str]) -> bool:
    if isinstance(value, list):
        return bool(value) and all(_has(item, parts) for item in value)
    if not parts:
        return True
    return (
        isinstance(value, dict)
        and parts[0] in value
        and _has(value[parts[0]], parts[1:])
    )


@dataclass(frozen=True)
class _Walk:
    declared: Mapping[str, Declared]
    lookup: Lookup
    opaque: frozenset[str]
    parents: frozenset[str]
    accepted: set[tuple[Resolver, str]] = field(default_factory=set)

    def visit(self, value: Any, path: str) -> None:
        if isinstance(value, list):
            for item in value:
                self.visit(item, path)
        elif isinstance(value, dict):
            for key, child in value.items():
                self._visit_key(key, child, f"{path}.{key}" if path else key)

    def _visit_key(self, key: str, child: Any, name: str) -> None:
        if name in self.opaque:
            return
        field = self.declared.get(name)
        is_parent = name in self.parents and (
            isinstance(child, dict) or _holds_objects(child)
        )
        if not is_parent:
            if isinstance(field, Field):
                self._check(child, field)
                return
            if field is None and is_id_like(key) and not _may_pass(key, child):
                raise UndeclaredField(name)
        self.visit(child, name)

    def _check(self, value: Any, field: Field) -> None:
        if isinstance(value, list):
            for item in value:
                self._check(item, field)
        elif value is not None and value != "":
            raw = clean_id(value)
            if raw is None:
                raise ForeignId
            self._check_once(raw, _same_id(raw), field.resolver)
        elif field.null == "refuse":
            raise ForeignId
        elif field.null == "keep_owner":
            self._check_once("", "", field.resolver)

    def _check_once(self, raw: str, same: str, resolver: Resolver) -> None:
        """A resolver can cost a query, and a body can repeat an id without end."""
        if (resolver, same) in self.accepted:
            return
        if not _is_own(raw, resolver, self.lookup):
            raise ForeignId
        self.accepted.add((resolver, same))


def _may_pass(key: str, value: object) -> bool:
    if key in SHARED_UNCHECKED:
        return True
    is_noun = name_words(key)[-1] in ID_NOUNS
    return is_noun and (value is None or isinstance(value, bool))
