import ast
import sys
from collections.abc import Iterator
from importlib.util import resolve_name
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest import mock

from django.db.models import Model
from django.test import SimpleTestCase

import common.cache_utils
from common.cache_utils import invalidate_obj

ALLOWED_ROOTS: frozenset[str] = frozenset(sys.stdlib_module_names) | {
    "cacheops",
    "django",
    "telemetry",
}
MODULE_PATH: Path = Path(common.cache_utils.__file__).resolve()


def _imported_roots(source: str, package: str) -> Iterator[str]:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.partition(".")[0]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                target = resolve_name("." * node.level + (node.module or ""), package)
            else:
                target = node.module or ""
            yield target.partition(".")[0]


class CacheUtilsOwnershipTest(SimpleTestCase):
    def test_cache_utils_imports_no_domain_app(self) -> None:
        roots = set(_imported_roots(MODULE_PATH.read_text(), "common"))
        self.assertEqual(sorted(roots - ALLOWED_ROOTS), [])

    def test_collector_sees_nested_domain_import(self) -> None:
        source = "def f():\n    from org.models import X\n"
        self.assertIn("org", set(_imported_roots(source, "common")))

    def test_logger_name(self) -> None:
        obj = cast(Model, SimpleNamespace(pk=7))
        with (
            mock.patch("common.cache_utils._cacheops_invalidate_obj") as evict,
            self.assertLogs("common.cache_utils", level="DEBUG") as logs,
        ):
            invalidate_obj(obj)
        evict.assert_called_once_with(obj)
        self.assertIn("cache_invalidate", "".join(logs.output))
