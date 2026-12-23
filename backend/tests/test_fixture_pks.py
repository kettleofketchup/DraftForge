"""Fixture data modules must not claim each other's fixed pks."""

import importlib
import pkgutil
from collections import defaultdict
from collections.abc import Iterable, Iterator, ValuesView
from types import ModuleType

from django.test import SimpleTestCase

import tests.data
from tests.data.models import TestLeague, TestOrganization, TestUser

Fixture = TestOrganization | TestLeague | TestUser
FIXTURE_TYPES: tuple[type[Fixture], ...] = (TestOrganization, TestLeague, TestUser)


def _data_modules() -> Iterator[ModuleType]:
    for info in pkgutil.iter_modules(tests.data.__path__):
        if info.name != "models":
            yield importlib.import_module(f"tests.data.{info.name}")


def _fixtures(value: object) -> Iterable[Fixture]:
    if isinstance(value, FIXTURE_TYPES):
        return (value,)
    if isinstance(value, dict):
        value = value.values()
    if isinstance(value, (list, tuple, set, frozenset, ValuesView)):
        return (v for v in value if isinstance(v, FIXTURE_TYPES))
    return ()


def _label(fixture: Fixture) -> str:
    return str(fixture.username) if isinstance(fixture, TestUser) else fixture.name


def _collisions(kind: type[Fixture]) -> dict[int, dict[str, set[str]]]:
    # pk -> name/username -> declaring modules; re-exports share the name.
    claims: dict[int, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for module in _data_modules():
        for value in vars(module).values():
            for fixture in _fixtures(value):
                if isinstance(fixture, kind) and fixture.pk is not None:
                    claims[fixture.pk][_label(fixture)].add(module.__name__)
    return {pk: dict(names) for pk, names in claims.items() if len(names) > 1}


class FixturePkUniquenessTest(SimpleTestCase):
    def test_organization_pks_are_unique(self) -> None:
        self.assertEqual(_collisions(TestOrganization), {})

    def test_league_pks_are_unique(self) -> None:
        self.assertEqual(_collisions(TestLeague), {})

    def test_user_pks_are_unique(self) -> None:
        self.assertEqual(_collisions(TestUser), {})
