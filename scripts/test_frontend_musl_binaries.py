#!/usr/bin/env python3
"""Tests for scripts/frontend_musl_binaries.py (stdlib only).

python3 -I scripts/test_frontend_musl_binaries.py
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from frontend_musl_binaries import musl_binaries  # noqa: E402

MUSL = {"os": ["linux"], "cpu": ["x64"], "libc": ["musl"], "optional": True}


def write_lock(frontend: Path, packages: dict[str, dict[str, object]]) -> None:
    (frontend / "package-lock.json").write_text(
        json.dumps({"packages": {"": {"name": "frontend"}} | packages})
    )


class MissingMuslBinariesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.frontend = Path(self.tmp.name)
        (self.frontend / "node_modules").mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_lists_linux_x64_musl_packages_with_install_state(self) -> None:
        write_lock(
            self.frontend,
            {
                "node_modules/@rollup/rollup-linux-x64-musl": MUSL
                | {"version": "4.69.2"},
                "node_modules/@oxc/binding-linux-x64-musl": MUSL | {"version": "0.1.0"},
                "node_modules/@rollup/rollup-linux-arm64-musl": MUSL
                | {"cpu": ["arm64"], "version": "4.69.2"},
                "node_modules/@rollup/rollup-linux-x64-gnu": MUSL
                | {"libc": ["glibc"], "version": "4.69.2"},
                "node_modules/rollup": {"version": "4.69.2"},
            },
        )
        (self.frontend / "node_modules/@oxc/binding-linux-x64-musl").mkdir(parents=True)
        self.assertEqual(
            musl_binaries(self.frontend),
            [
                ("@oxc/binding-linux-x64-musl@0.1.0", True),
                ("@rollup/rollup-linux-x64-musl@4.69.2", False),
            ],
        )

    def test_nested_package_uses_its_own_name(self) -> None:
        write_lock(
            self.frontend,
            {
                "node_modules/a/node_modules/@x/bin-linux-x64-musl": MUSL
                | {"version": "1.0.0"}
            },
        )
        self.assertEqual(
            musl_binaries(self.frontend), [("@x/bin-linux-x64-musl@1.0.0", False)]
        )

    def test_name_locked_at_two_depths_installs_the_top_level_version(self) -> None:
        write_lock(
            self.frontend,
            {
                "node_modules/a/node_modules/@x/bin-linux-x64-musl": MUSL
                | {"version": "2.0.0"},
                "node_modules/@x/bin-linux-x64-musl": MUSL | {"version": "1.0.0"},
            },
        )
        (self.frontend / "node_modules/@x/bin-linux-x64-musl").mkdir(parents=True)
        self.assertEqual(
            musl_binaries(self.frontend), [("@x/bin-linux-x64-musl@1.0.0", True)]
        )

    def test_no_node_modules_is_a_no_op(self) -> None:
        write_lock(
            self.frontend,
            {"node_modules/@x/bin-linux-x64-musl": MUSL | {"version": "1.0.0"}},
        )
        (self.frontend / "node_modules").rmdir()
        self.assertEqual(musl_binaries(self.frontend), [])


if __name__ == "__main__":
    unittest.main()
