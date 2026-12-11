"""Image tags the test and dev stacks run: this checkout's content hash, else :latest.

docker-compose.test.yaml and the debug files read DF_BACKEND_DEV_TAG,
DF_FRONTEND_DEV_TAG and DF_NGINX_TAG; scripts.slots sets them on every compose
call, so one checkout's pull or build cannot change what another checkout runs.
A tag already in the environment wins (CI pins them once its images are in place).

CLI (from the repo root):
    python -m scripts.stack_images env      # KEY=VALUE lines, for $GITHUB_ENV
    python -m scripts.stack_images missing  # pull recipes for hash images not present locally

With DF_PW_CONTAINER=1 both also cover the playwright-runner image (DF_PW_IMAGE).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

ROOT: Final[Path] = Path(__file__).resolve().parent.parent
REGISTRY: Final = "ghcr.io/kettleofketchup/draftforge"
HASH_RE: Final = re.compile(r"[0-9a-f]{64}")
PW_IMAGE_ENV: Final = "DF_PW_IMAGE"


@dataclass(frozen=True)
class StackImage:
    name: str
    service: str
    env: str
    pull_recipe: str


STACK_IMAGES: Final = (
    StackImage(
        "backend-dev", "backend", "DF_BACKEND_DEV_TAG", "docker::backend::pull-dev"
    ),
    StackImage(
        "frontend-dev", "frontend", "DF_FRONTEND_DEV_TAG", "docker::frontend::pull-dev"
    ),
    StackImage("nginx", "nginx", "DF_NGINX_TAG", "docker::nginx::pull"),
)
PW_IMAGE: Final = StackImage(
    "playwright-runner", "playwright", PW_IMAGE_ENV, "docker::frontend::pull-pw"
)


def content_hash(service: str, root: Path) -> str | None:
    try:
        out = subprocess.run(
            [str(root / "scripts" / "hash-docker-image.sh"), service, str(root)],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return out if HASH_RE.fullmatch(out) else None


def image_present(ref: str) -> bool:
    try:
        return (
            subprocess.run(
                ["docker", "image", "inspect", "--format", "{{.Id}}", ref],
                capture_output=True,
                check=False,
            ).returncode
            == 0
        )
    except OSError:
        return False


def _warn(msg: str) -> None:
    print(msg, file=sys.stderr)


def _local_hash(img: StackImage, root: Path) -> str | None:
    """This checkout's hash for img when that image is present locally."""
    h = content_hash(img.service, root)
    if h is not None and image_present(f"{REGISTRY}/{img.name}:{h}"):
        return h
    return None


def _fallback_warning(img: StackImage, root: Path) -> str:
    h = content_hash(img.service, root)
    want = f"{img.name}:{h[:12]}" if h else f"{img.name}:<hash unknown>"
    return (
        f"warning: {want} (this checkout's content hash) is not present locally; "
        f"running {img.name}:latest, which may not match this checkout's dependencies "
        "(`just docker::test-pull` or `just test::setup` provides it)"
    )


def resolve_tags(
    root: Path = ROOT,
    environ: Mapping[str, str] | None = None,
    warn: Callable[[str], None] = _warn,
) -> dict[str, str]:
    """DF_*_TAG for each stack image: the caller's value, else the local hash, else latest."""
    environ = os.environ if environ is None else environ
    tags: dict[str, str] = {}
    for img in STACK_IMAGES:
        pinned = environ.get(img.env, "")
        if pinned:
            tags[img.env] = pinned
            continue
        h = _local_hash(img, root)
        if h is None:
            warn(_fallback_warning(img, root))
        tags[img.env] = h or "latest"
    return tags


def resolve_pw_image(
    root: Path = ROOT,
    environ: Mapping[str, str] | None = None,
    warn: Callable[[str], None] = _warn,
) -> str:
    environ = os.environ if environ is None else environ
    pinned = environ.get(PW_IMAGE_ENV, "")
    if pinned:
        return pinned
    h = _local_hash(PW_IMAGE, root)
    if h is None:
        warn(_fallback_warning(PW_IMAGE, root))
    return f"{REGISTRY}/{PW_IMAGE.name}:{h or 'latest'}"


def _wants_pw(environ: Mapping[str, str]) -> bool:
    return environ.get("DF_PW_CONTAINER") == "1"


def missing_pulls(
    root: Path = ROOT, environ: Mapping[str, str] | None = None
) -> list[str]:
    """The pull recipes for images whose hash tag is not local and not pinned by the caller."""
    environ = os.environ if environ is None else environ
    images = [*STACK_IMAGES, *([PW_IMAGE] if _wants_pw(environ) else [])]
    return [
        img.pull_recipe
        for img in images
        if not environ.get(img.env, "") and _local_hash(img, root) is None
    ]


def env_lines(root: Path = ROOT, environ: Mapping[str, str] | None = None) -> list[str]:
    environ = os.environ if environ is None else environ
    lines = [f"{k}={v}" for k, v in resolve_tags(root, environ).items()]
    if _wants_pw(environ):
        lines.append(f"{PW_IMAGE_ENV}={resolve_pw_image(root, environ)}")
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.stack_images")
    parser.add_argument("cmd", choices=["env", "missing"])
    ns = parser.parse_args(argv)
    out = env_lines() if ns.cmd == "env" else missing_pulls()
    for line in out:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
