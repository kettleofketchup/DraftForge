"""Params for the full lists (``/tournaments/``, ``/tournaments-basic/``): always paged."""

from dataclasses import dataclass
from urllib.parse import urlencode

from django.http import QueryDict
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.pagination import PageNumberPagination

from tournament.listing import DEFAULT_PAGE_SIZE, INTEGER_MESSAGE, MAX_PAGE_SIZE

INVALID_PAGE_MESSAGE = PageNumberPagination.invalid_page_message


@dataclass(frozen=True)
class FullListParams:
    organization: int | None
    league: int | None
    page: int
    page_size: int

    def cache_key(self, prefix: str) -> str:
        pairs = [
            (name, str(value))
            for name, value in (
                ("organization", self.organization),
                ("league", self.league),
                ("page", self.page),
                ("page_size", self.page_size),
            )
            if value is not None
        ]
        return f"{prefix}:{urlencode(pairs)}"


def _positive_int(raw: str | None) -> int | None:
    text = (raw or "").strip()
    if not (text.isascii() and text.isdigit()) or int(text) < 1:
        return None
    return int(text)


def _filter_id(
    query_params: QueryDict, name: str, errors: dict[str, list[str]]
) -> int | None:
    raw = (query_params.get(name) or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        errors[name] = [INTEGER_MESSAGE]
        return None


def parse_full_list_params(
    query_params: QueryDict, *, filters: tuple[str, ...] = ()
) -> FullListParams:
    """Bad filters raise 400; a page that is not a positive integer raises 404."""
    errors: dict[str, list[str]] = {}
    values = {name: _filter_id(query_params, name, errors) for name in filters}
    if errors:
        raise ValidationError(errors)
    page = _positive_int(query_params.get("page", "1"))
    if page is None:
        raise NotFound(INVALID_PAGE_MESSAGE)
    page_size = _positive_int(query_params.get("page_size")) or DEFAULT_PAGE_SIZE
    return FullListParams(
        organization=values.get("organization"),
        league=values.get("league"),
        page=page,
        page_size=min(page_size, MAX_PAGE_SIZE),
    )
