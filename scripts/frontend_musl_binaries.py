#!/usr/bin/env python3
"""Install the musl native binaries the Alpine frontend container needs.

The test stack bind-mounts the host's frontend/ (node_modules included) into a
node:alpine container. npm on a glibc host skips optional packages locked to
libc=musl, so the container crash-loops on e.g. @rollup/rollup-linux-x64-musl.
When any musl/linux/x64 package from package-lock.json is missing, this installs
all of them at their locked versions in one --no-save call: npm prunes earlier
--no-save installs as extraneous. A no-op when none is missing or node_modules
does not exist yet.

    python3 -I scripts/frontend_musl_binaries.py [--root <repo>] [--check]
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path


def musl_binaries(frontend: Path) -> list[tuple[str, bool]]:
    """(name@version, installed) for each locked musl/linux/x64 package name.

    npm can only place a --no-save install at the top level, so a name locked at
    several depths yields its top-level entry; nested copies resolve to it.
    """
    lock = frontend / "package-lock.json"
    if not lock.is_file() or not (frontend / "node_modules").is_dir():
        return []
    packages: dict[str, dict[str, object]] = json.loads(lock.read_text())["packages"]
    chosen: dict[str, tuple[int, str]] = {}
    for path, meta in packages.items():
        if not (
            path.startswith("node_modules/")
            and meta.get("libc") == ["musl"]
            and meta.get("os") == ["linux"]
            and meta.get("cpu") == ["x64"]
        ):
            continue
        name = path.rsplit("node_modules/", 1)[1]
        depth = path.count("node_modules/")
        if name not in chosen or depth < chosen[name][0]:
            chosen[name] = (depth, str(meta["version"]))
    return [
        (f"{name}@{version}", (frontend / "node_modules" / name).is_dir())
        for name, (_, version) in sorted(chosen.items())
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[1]
    )
    parser.add_argument("--check", action="store_true", help="list, do not install")
    args = parser.parse_args(argv)
    frontend = args.root / "frontend"
    binaries = musl_binaries(frontend)
    missing = [spec for spec, installed in binaries if not installed]
    if not missing or args.check:
        print("\n".join(missing))
        return 1 if missing and args.check else 0
    specs = [spec for spec, _ in binaries]
    print(f"Installing musl binaries for the frontend container: {' '.join(specs)}")
    return subprocess.run(
        [
            "npm",
            "install",
            "--no-save",
            "--force",
            "--ignore-scripts",
            "--no-audit",
            "--no-fund",
            *specs,
        ],
        cwd=frontend,
        check=False,
    ).returncode


if __name__ == "__main__":
    sys.exit(main())
