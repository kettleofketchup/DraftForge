"""What an organization's site may serve, one rule per route and method."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

from django.http import HttpRequest, HttpResponse


@dataclass(frozen=True)
class Lookup:
    request: HttpRequest
    organization_id: int
    raw: str
    kwargs: Mapping[str, Any]
    body: Mapping[str, Any]


@dataclass(frozen=True)
class Resolver:
    """Finds the organization that owns an id. None means nobody does.

    `raw` is "" when a `null="keep_owner"` field is cleared. The resolver then
    answers who would own the object without that field.
    """

    name: str
    find: Callable[[Lookup], int | None]


@dataclass(frozen=True)
class Field:
    resolver: Resolver
    required: bool = False
    null: Literal["allow", "keep_owner", "refuse"] = "refuse"

    def __post_init__(self) -> None:
        if self.required and self.null != "refuse":
            raise ValueError("A required field can't be null.")


@dataclass(frozen=True)
class Unchecked:
    reason: str


@dataclass(frozen=True)
class Nested:
    """A child id the view itself looks up under its owned parent."""

    kind: str
    reason: str


class SiteOrg:
    """Query value that stands for the site's own organization."""


SITE_ORG: Final = SiteOrg()

NESTED_KINDS: frozenset[str] = frozenset()
UNCHECKED_KWARGS: Final = frozenset({"user_id", "user_pk", "steam_account_id"})
# (route, kwarg) -> why an id-like name holds a fixed word
PLAIN_KWARGS: Mapping[tuple[str, str], str] = {}
# name -> why it isn't one of our ids
OUTSIDE_NUMBERS: Mapping[str, str] = {
    "steam_league_id": "Steam's number for a league",
    "lobby_steam_league_id": "Steam's number for the league a lobby is made in",
}
# (route, name) -> why the view treats everything below it as plain data
OPAQUE_SUBTREES: Mapping[tuple[str, str], str] = {}

type ReadMultipart = Callable[[HttpRequest], HttpResponse | None]
type PathValue = Resolver | Nested | Unchecked
type Declared = Field | Unchecked
type Fields = Mapping[str, Resolver | Field | Unchecked]


def _declared(fields: Fields | None) -> dict[str, Declared]:
    declared: dict[str, Declared] = {}
    for name, value in (fields or {}).items():
        if isinstance(value, Resolver):
            value = Field(value)
        if not isinstance(value, Field | Unchecked):
            raise TypeError(f"{name}: expected a Resolver, Field or Unchecked")
        declared[name] = value
    return declared


class Served:
    """A route that reaches its view once its ids are checked."""

    def __init__(
        self,
        *,
        path: Mapping[str, PathValue],
        query: Fields | None = None,
        body: Fields | None = None,
        drop: Iterable[str] = (),
        opaque: Iterable[str] = (),
        multipart: ReadMultipart | None = None,
        hook: "Hooked | None" = None,
    ) -> None:
        if hook and (hook.path or hook.query or hook.body or hook.drop or hook.opaque):
            raise TypeError("Declare ids on the rule, not on its hook.")
        self.path = dict(path)
        self.query = _declared(query)
        self.body = _declared(body)
        self.drop = frozenset(drop)
        self.opaque = frozenset(opaque)
        self.multipart = multipart
        self.hook = hook


class Hooked(Served):
    """The view narrows its own answer. `test` names the test that shows it."""

    def __init__(
        self,
        reason: str,
        *,
        test: str,
        query: Fields | None = None,
        body: Fields | None = None,
        drop: Iterable[str] = (),
        opaque: Iterable[str] = (),
        **path: PathValue,
    ) -> None:
        super().__init__(path=path, query=query, body=body, drop=drop, opaque=opaque)
        self.reason = reason
        self.test = test


class Owned(Served):
    """Every declared id belongs to the site's organization."""

    def __init__(
        self,
        *,
        query: Fields | None = None,
        body: Fields | None = None,
        drop: Iterable[str] = (),
        opaque: Iterable[str] = (),
        multipart: ReadMultipart | None = None,
        hook: Hooked | None = None,
        **path: PathValue,
    ) -> None:
        super().__init__(
            path=path,
            query=query,
            body=body,
            drop=drop,
            opaque=opaque,
            multipart=multipart,
            hook=hook,
        )


class Forced(Served):
    """Query parameters are replaced or removed before the view reads them."""

    def __init__(
        self,
        *,
        query: Mapping[str, Resolver | Field | Unchecked | SiteOrg],
        drop: Iterable[str] = (),
        hook: Hooked | None = None,
        **path: PathValue,
    ) -> None:
        self.site_params = frozenset(
            name for name, value in query.items() if isinstance(value, SiteOrg)
        )
        checked = {k: v for k, v in query.items() if not isinstance(v, SiteOrg)}
        super().__init__(path=path, query=checked, drop=drop, hook=hook)


class Neutral(Served):
    """Holds no organization's data, or only the signed-in person's own account."""

    def __init__(
        self,
        reason: str,
        *,
        query: Fields | None = None,
        body: Fields | None = None,
        drop: Iterable[str] = (),
        opaque: Iterable[str] = (),
        **path: Unchecked,
    ) -> None:
        super().__init__(path=path, query=query, body=body, drop=drop, opaque=opaque)
        self.reason = reason


@dataclass(frozen=True)
class Refused:
    reason: str


@dataclass(frozen=True)
class Login:
    """Starts a sign-in on the canonical host."""


type Rule = Owned | Forced | Hooked | Neutral | Refused | Login
type RoutePolicies = dict[str, dict[str, Rule]]
