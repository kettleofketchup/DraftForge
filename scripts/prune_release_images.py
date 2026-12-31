#!/usr/bin/env python3
"""Remove old DraftForge release images after `just dev::release` (stdlib only).

Every release pulls ~2.3G of backend/frontend/nginx images and nothing removed
the old ones, which filled the prod disk. This keeps, per image, the running
version, the newest older version (the rollback target) and anything newer,
and removes the other X.Y.Z tags plus untagged images of those repositories.
`:latest` and content-hash tags belong to the prod/test stacks and are kept.
A tag that cannot be removed (still in use) is reported and skipped.

    python3 -I scripts/prune_release_images.py 0.29.0 [--keep-previous N] [--dry-run]
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from typing import Final

REGISTRY: Final = "ghcr.io/kettleofketchup/draftforge"
IMAGES: Final = ("backend", "frontend", "nginx")
VERSION_RE: Final = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

Runner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


def _run(cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(cmd), capture_output=True, text=True, check=False)


def parse_version(tag: str) -> tuple[int, int, int] | None:
    m = VERSION_RE.match(tag)
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def tags_to_remove(tags: Sequence[str], current: str, keep_previous: int) -> list[str]:
    """X.Y.Z tags older than `current`, minus the newest `keep_previous` of them."""
    cur = parse_version(current)
    if cur is None:
        raise ValueError(f"current version {current!r} is not X.Y.Z")
    older = sorted(
        (v, t) for t in tags if (v := parse_version(t)) is not None and v < cur
    )
    drop = older[: max(len(older) - keep_previous, 0)]
    return [t for _, t in drop]


def local_tags(repo: str, run: Runner) -> list[str]:
    out = run(["docker", "images", "--format", "{{.Tag}}", repo])
    return [t for t in out.stdout.split() if t] if out.returncode == 0 else []


def dangling_ids(repo: str, run: Runner) -> list[str]:
    out = run(
        ["docker", "images", "--filter", "dangling=true", "-q", "--no-trunc", repo]
    )
    return sorted(set(out.stdout.split())) if out.returncode == 0 else []


def prune(
    current: str,
    keep_previous: int = 1,
    dry_run: bool = False,
    run: Runner = _run,
) -> tuple[list[str], list[str]]:
    """Return (removed, failed) image references."""
    removed: list[str] = []
    failed: list[str] = []
    for name in IMAGES:
        repo = f"{REGISTRY}/{name}"
        refs = [
            f"{repo}:{t}"
            for t in tags_to_remove(local_tags(repo, run), current, keep_previous)
        ]
        refs += dangling_ids(repo, run)
        for ref in refs:
            if dry_run:
                removed.append(ref)
                continue
            result = run(["docker", "rmi", ref])
            (removed if result.returncode == 0 else failed).append(ref)
    return removed, failed


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("current", help="the version now running (X.Y.Z)")
    parser.add_argument("--keep-previous", type=int, default=1)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if parse_version(args.current) is None:
        print(f"error: {args.current!r} is not X.Y.Z", file=sys.stderr)
        return 2
    removed, failed = prune(args.current, args.keep_previous, args.dry_run)
    verb = "would remove" if args.dry_run else "removed"
    for ref in removed:
        print(f"{verb} {ref}")
    for ref in failed:
        print(f"WARNING: could not remove {ref} (in use?)", file=sys.stderr)
    print(f"image prune: {verb} {len(removed)}, skipped {len(failed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
