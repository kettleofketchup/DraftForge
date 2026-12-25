#!/usr/bin/env python3
"""Tests for scripts/prune_release_images.py (stdlib only).

python3 -I scripts/test_prune_release_images.py
"""

import subprocess
import sys
import unittest
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from prune_release_images import REGISTRY, prune, tags_to_remove  # noqa: E402


class TagsToRemoveTests(unittest.TestCase):
    def test_keeps_current_previous_newer_and_non_versions(self) -> None:
        tags = ["0.9.0", "0.18.0", "0.27.0", "0.28.0", "0.29.0", "0.30.0", "latest"]
        tags.append("9f2d02736dd090f6ea5955e2e31d892baa06d9d74de193db5f37a3b42f0dcde8")
        self.assertEqual(
            tags_to_remove(tags, "0.29.0", 1), ["0.9.0", "0.18.0", "0.27.0"]
        )

    def test_sorts_numerically_not_lexically(self) -> None:
        self.assertEqual(
            tags_to_remove(["0.10.0", "0.9.0", "0.2.0"], "0.11.0", 1),
            ["0.2.0", "0.9.0"],
        )

    def test_keep_previous_zero_and_large(self) -> None:
        tags = ["0.1.0", "0.2.0", "0.3.0"]
        self.assertEqual(tags_to_remove(tags, "0.3.0", 0), ["0.1.0", "0.2.0"])
        self.assertEqual(tags_to_remove(tags, "0.3.0", 5), [])

    def test_rejects_non_version_current(self) -> None:
        with self.assertRaises(ValueError):
            tags_to_remove(["0.1.0"], "latest", 1)


class FakeDocker:
    def __init__(
        self, tags: dict[str, list[str]], dangling: dict[str, list[str]], busy: set[str]
    ) -> None:
        self.tags, self.dangling, self.busy = tags, dangling, busy
        self.rmi: list[str] = []

    def __call__(self, cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
        cmd = list(cmd)
        if cmd[:2] == ["docker", "rmi"]:
            self.rmi.append(cmd[2])
            return subprocess.CompletedProcess(
                cmd, 1 if cmd[2] in self.busy else 0, "", ""
            )
        repo = cmd[-1]
        if "dangling=true" in cmd:
            out = self.dangling.get(repo, [])
        else:
            out = self.tags.get(repo, [])
        return subprocess.CompletedProcess(cmd, 0, "\n".join(out), "")


class PruneTests(unittest.TestCase):
    def setUp(self) -> None:
        b, f = f"{REGISTRY}/backend", f"{REGISTRY}/frontend"
        self.docker = FakeDocker(
            tags={
                b: ["0.27.0", "0.28.0", "0.29.0", "latest"],
                f: ["0.25.0", "0.26.0", "0.29.0"],
            },
            dangling={b: ["sha256:aaa"]},
            busy={f"{REGISTRY}/frontend:0.25.0"},
        )

    def test_removes_old_tags_and_dangling_and_reports_failures(self) -> None:
        removed, failed = prune("0.29.0", 1, run=self.docker)
        self.assertEqual(removed, [f"{REGISTRY}/backend:0.27.0", "sha256:aaa"])
        self.assertEqual(failed, [f"{REGISTRY}/frontend:0.25.0"])

    def test_dry_run_removes_nothing(self) -> None:
        removed, failed = prune("0.29.0", 1, dry_run=True, run=self.docker)
        self.assertEqual(self.docker.rmi, [])
        self.assertEqual(len(removed), 2 + 1)
        self.assertEqual(failed, [])


if __name__ == "__main__":
    unittest.main()
