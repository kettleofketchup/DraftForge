import ast
import tempfile
from collections.abc import Iterator
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

ALLOWED = ("backend/urls/__init__.py", "backend/asgi.py", "app/middleware.py")
ALLOWED_DIRS = ("orgsites", "tests")


def _imported_modules(tree: ast.AST) -> Iterator[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module


def orgsites_importers(root: Path) -> list[str]:
    importers: list[str] = []
    for package in sorted(root.glob("*/")):
        if package.name in ALLOWED_DIRS or package.name.startswith("."):
            continue
        for path in sorted(package.rglob("*.py")):
            relative = path.relative_to(root).as_posix()
            if relative in ALLOWED:
                continue
            modules = _imported_modules(ast.parse(path.read_text(encoding="utf-8")))
            if any(name.split(".")[0] == "orgsites" for name in modules):
                importers.append(relative)
    return importers


class OrgSitesBoundaryTests(SimpleTestCase):
    def test_core_apps_do_not_import_orgsites(self) -> None:
        self.assertEqual(orgsites_importers(Path(settings.BASE_DIR)), [])

    def test_the_scan_sees_core_apps(self) -> None:
        self.assertTrue((Path(settings.BASE_DIR) / "org" / "features.py").is_file())

    def test_the_scan_finds_every_import_form(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = {
                "org/a.py": "from orgsites.services import set_label",
                "org/b.py": "import orgsites.models as m",
                "org/deep/c.py": "def f():\n    from orgsites import labels",
                "org/d.py": "import org.orgsites_like",
                "app/middleware.py": "import orgsites",
                "tests/populate/x.py": "import orgsites",
                "orgsites/views.py": "import orgsites",
            }
            for name, source in sources.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source, encoding="utf-8")
            self.assertEqual(
                orgsites_importers(root), ["org/a.py", "org/b.py", "org/deep/c.py"]
            )
