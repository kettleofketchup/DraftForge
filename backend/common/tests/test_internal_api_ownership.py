import ast
import sys
from collections.abc import Iterator
from importlib.util import resolve_name
from pathlib import Path

from django.test import SimpleTestCase
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.settings import api_settings

import common.internal_api
from common.internal_api.auth import InternalServiceAuth, IsInternalService

ALLOWED_ROOTS: frozenset[str] = frozenset(sys.stdlib_module_names) | {
    "django",
    "rest_framework",
    "telemetry",
    "common",
}
PACKAGE_DIR: Path = Path(common.internal_api.__file__).resolve().parent
BACKEND_DIR: Path = PACKAGE_DIR.parents[1]
INTERNAL_PREFIX: str = "api/internal/"


def _module_name(path: Path) -> str:
    parts = path.relative_to(BACKEND_DIR).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _imported_roots(path: Path) -> Iterator[str]:
    module = _module_name(path)
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.partition(".")[0]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                target = resolve_name("." * node.level + (node.module or ""), package)
            else:
                target = node.module or ""
            yield target.partition(".")[0]


def _internal_patterns(
    patterns: list[URLPattern | URLResolver], prefix: str = ""
) -> Iterator[tuple[str, URLPattern]]:
    for entry in patterns:
        route = prefix + str(entry.pattern)
        if isinstance(entry, URLResolver):
            if INTERNAL_PREFIX.startswith(route) or route.startswith(INTERNAL_PREFIX):
                yield from _internal_patterns(entry.url_patterns, route)
        elif route.startswith(INTERNAL_PREFIX):
            yield route, entry


class InternalApiOwnershipTest(SimpleTestCase):
    def test_common_internal_api_imports_no_domain_app(self) -> None:
        files = sorted(PACKAGE_DIR.rglob("*.py"))
        self.assertTrue(
            {"auth.py", "validation.py"} <= {f.name for f in files},
            [f.name for f in files],
        )
        for path in files:
            with self.subTest(path=path.name):
                self.assertEqual(sorted(set(_imported_roots(path)) - ALLOWED_ROOTS), [])


class InternalApiSettingsTest(SimpleTestCase):
    def test_drf_default_authentication_includes_internal_service_auth(
        self,
    ) -> None:
        self.assertIn(InternalServiceAuth, api_settings.DEFAULT_AUTHENTICATION_CLASSES)

    def test_every_internal_route_requires_internal_service(self) -> None:
        routes = list(_internal_patterns(get_resolver().url_patterns))
        self.assertGreater(len(routes), 20)
        for route, pattern in routes:
            view_class = getattr(pattern.callback, "cls", None)
            if view_class is None:
                continue
            with self.subTest(route=route):
                self.assertIn(IsInternalService, view_class.permission_classes)
