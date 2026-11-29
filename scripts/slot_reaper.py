from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final

from scripts.slots import (
    ENGINE_ID_ENV,
    REAL_HOST,
    REAPER_SERVICE,
    REAPER_TIMER,
    Host,
    SlotError,
    check_root,
)

UNIT_ENV_ALLOW: Final = (
    "PATH",
    "DOCKER_HOST",
    "DF_SLOT_STALE_HOURS",
    "DF_SLOT_DONE_STALE_HOURS",
)
SAFE_PATH_RE: Final = re.compile(r"^[A-Za-z0-9._/@+-]+$")
VERBS: Final = ("render", "install", "uninstall", "status")

HOST: Host = REAL_HOST


def main_checkout(root: Path, host: Host) -> Path:
    main = host.common_dir(root).parent
    if not SAFE_PATH_RE.fullmatch(str(main)):
        raise SlotError(
            f"main checkout path {main} contains characters the unit file cannot hold "
            "safely; move the checkout"
        )
    py = main / ".venv" / "bin" / "python"
    if not py.exists():
        raise SlotError(f"{py} not found; run ./dev in {main} first")
    return main


def captured_env(environ: Mapping[str, str], engine_id: str) -> dict[str, str]:
    env = {k: environ[k] for k in UNIT_ENV_ALLOW if environ.get(k)}
    env[ENGINE_ID_ENV] = engine_id
    return env


def env_line(name: str, value: str) -> str:
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise SlotError(
            f"{name} contains a control character; the unit file cannot hold it"
        )
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return f'Environment="{name}={escaped}"'


def render_service(main: Path, env: Mapping[str, str]) -> str:
    env_lines = [
        env_line(k, env[k]) for k in (*UNIT_ENV_ALLOW, ENGINE_ID_ENV) if k in env
    ]
    lines = [
        "[Unit]",
        "Description=DraftForge: free idle test stack slots",
        "",
        "[Service]",
        "Type=oneshot",
        f"WorkingDirectory={main}",
        f"ExecStart={main}/.venv/bin/python -m scripts.slots --root {main} reap --stale",
        *env_lines,
        "Nice=10",
        "TimeoutStartSec=15min",
    ]
    return "\n".join(lines) + "\n"


def render_timer() -> str:
    lines = [
        "[Unit]",
        "Description=DraftForge: sweep idle test stack slots every 30 minutes",
        "",
        "[Timer]",
        "OnBootSec=1h",
        "OnUnitActiveSec=30min",
        "RandomizedDelaySec=2min",
        f"Unit={REAPER_SERVICE}",
        "",
        "[Install]",
        "WantedBy=timers.target",
    ]
    return "\n".join(lines) + "\n"


def render_units(root: Path, host: Host, environ: Mapping[str, str]) -> dict[str, str]:
    main = main_checkout(root, host)
    env = captured_env(environ, host.engine_id())
    return {REAPER_SERVICE: render_service(main, env), REAPER_TIMER: render_timer()}


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m scripts.slot_reaper")
    p.add_argument("--root", required=True)
    p.add_argument("verb", choices=VERBS)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    ns = _parser().parse_args(argv)
    root = Path(ns.root).resolve()
    refusal = check_root(root)
    if refusal is not None:
        print(refusal, file=sys.stderr)
        return 2
    try:
        if ns.verb == "render":
            for name, text in render_units(root, HOST, os.environ).items():
                print(f"# {name}\n{text}", end="")
        else:
            raise SlotError(f"reaper {ns.verb}: not implemented")
    except SlotError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
