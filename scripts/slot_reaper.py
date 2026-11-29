from __future__ import annotations

import argparse
import getpass
import os
import re
import shutil
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Final

from scripts.slots import (
    ENGINE_ID_ENV,
    ENGINE_ID_FORMAT,
    REAL_HOST,
    REAPER_SERVICE,
    REAPER_TIMER,
    SLOT_COUNT,
    Host,
    SlotError,
    _read_reservation,
    atomic_write,
    check_root,
    is_ci,
    reaper_installed,
    registry_dir,
    systemd_user_dir,
)

UNIT_ENV_ALLOW: Final = (
    "PATH",
    "DOCKER_HOST",
    "DF_SLOT_STALE_HOURS",
    "DF_SLOT_DONE_STALE_HOURS",
)
SAFE_PATH_RE: Final = re.compile(r"^[A-Za-z0-9._/@+-]+$")
VERBS: Final = ("render", "install", "uninstall", "status")
DRIFT_KEYS: Final = frozenset(
    {
        "ExecStartPre",
        "ExecStart",
        "WorkingDirectory",
        "Type",
        "Unit",
        "OnBootSec",
        "OnUnitActiveSec",
    }
)
# Fails the run (visible in `status`) when the main checkout's code predates the
# engine guard, so an old checkout never sweeps without it.
SUPPORT_CHECK: Final = "import scripts.slots as s; s.ENGINE_ID_ENV; s.ENGINE_ID_FORMAT"
SHOW_PROPS: Final = (
    "Result",
    "ExecMainStatus",
    "ExecMainExitTimestamp",
    "ConditionResult",
    "AssertResult",
)
ENV_UNESCAPE_RE: Final = re.compile(r"\\(.)|%%")
NO_SYSTEMD: Final = (
    "systemd user manager not available; the slot reaper timer needs "
    "systemctl --user (no cron fallback)"
)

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
        f'ExecStartPre={main}/.venv/bin/python -c "{SUPPORT_CHECK}"',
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


def smoke_argv(main: Path, env: Mapping[str, str], cmd: list[str]) -> list[str]:
    return [
        "systemd-run",
        "--user",
        "--wait",
        "--pipe",
        "--collect",
        "--quiet",
        "-p",
        f"WorkingDirectory={main}",
        *[f"--setenv={k}={v}" for k, v in env.items()],
        *cmd,
    ]


def _first_line(rc: int, out: str) -> str:
    return next((ln.strip() for ln in out.splitlines() if ln.strip()), f"exit {rc}")


def _warn(msg: str) -> None:
    print(f"warning: {msg}", file=sys.stderr)


def _require_systemd(host: Host, which: Callable[[str], str | None]) -> None:
    if which("systemctl") is None:
        raise SlotError(NO_SYSTEMD)
    rc, _ = host.run(["systemctl", "--user", "show-environment"], {}, True)
    if rc != 0:
        raise SlotError(NO_SYSTEMD)


def _check_shell_engine(root: Path, host: Host, environ: Mapping[str, str]) -> str:
    engine = host.engine_id()
    if host.engine_id() != engine:
        raise SlotError(
            "docker reports a different engine identity on every call; "
            "the reaper cannot tell whether it reaches the right engine"
        )
    if not environ.get("DOCKER_HOST"):
        rc, out = host.run(["docker", "context", "show"], {}, True)
        context = out.strip()
        if rc == 0 and context and context != "default":
            raise SlotError(
                f"DOCKER_HOST is unset but the active docker context is {context}; "
                "export DOCKER_HOST so the timer reaches the same engine"
            )
    if not host.all_df_containers():
        reg = registry_dir(root, host)
        reserved = sum(_read_reservation(reg, n) is not None for n in range(SLOT_COUNT))
        if reserved >= 2:
            _warn(
                f"docker here shows no df containers but {reserved} slots are "
                "reserved; check DOCKER_HOST points at the engine running the stacks"
            )
    return engine


def _smoke_test(host: Host, main: Path, env: Mapping[str, str], engine: str) -> None:
    rc, out = host.run(
        smoke_argv(main, env, ["docker", "info", "--format", ENGINE_ID_FORMAT]),
        {},
        True,
    )
    got = out.strip() if rc == 0 and out.strip() else f"nothing (exit {rc})"
    if got != engine:
        raise SlotError(f"under systemd, docker reaches {got} (expected {engine})")
    git = ["git", "-C", str(main), "rev-parse", "--show-toplevel"]
    rc, out = host.run(smoke_argv(main, env, git), {}, True)
    if rc != 0 or out.strip() != str(main):
        detail = f"exit {rc}" if rc != 0 else f"printed {out.strip() or 'nothing'}"
        raise SlotError(f"under systemd, git -C {main} rev-parse failed ({detail})")
    rc, out = host.run(smoke_argv(main, env, ["gh", "auth", "status"]), {}, True)
    gh = "ok"
    if rc != 0:
        gh = "failed"
        _warn(
            f"gh is not authenticated under systemd ({_first_line(rc, out)}); the 1h "
            "PR fast path will not fire, only the 4h rule and removed worktrees"
        )
    print(f"smoke test under systemd: docker engine {engine} ok, git ok, gh {gh}")


def _systemctl(host: Host, *args: str) -> None:
    rc, _ = host.run(["systemctl", "--user", *args], {}, True)
    if rc != 0:
        raise SlotError(f"systemctl --user {' '.join(args)} failed (exit {rc})")


def install(
    root: Path,
    host: Host,
    environ: Mapping[str, str],
    which: Callable[[str], str | None] = shutil.which,
) -> None:
    if is_ci() or environ.get("CI"):
        raise SlotError(
            "reaper install is not available in CI (CI or GITHUB_ACTIONS set)"
        )
    _require_systemd(host, which)
    main = main_checkout(root, host)
    engine = _check_shell_engine(root, host, environ)
    env = captured_env(environ, engine)
    _smoke_test(host, main, env, engine)
    d = systemd_user_dir()
    d.mkdir(parents=True, exist_ok=True)
    units = {REAPER_SERVICE: render_service(main, env), REAPER_TIMER: render_timer()}
    changed = False
    for name, text in units.items():
        if atomic_write(d / name, text, skip_if_same=True):
            changed = True
            print(f"wrote {d / name}")
    if changed:
        _systemctl(host, "daemon-reload")
    _systemctl(host, "enable", "--now", REAPER_TIMER)
    rc, out = host.run(
        ["systemctl", "--user", "show", REAPER_TIMER, "-p", "NextElapseUSecRealtime"]
        + ["--value"],
        {},
        True,
    )
    when = out.strip() if rc == 0 and out.strip() else "unknown"
    if changed:
        print(f"installed: next sweep {when} (every 30 min, from {main})")
    else:
        print(f"already installed (unchanged): next sweep {when}")
    user = environ.get("USER") or getpass.getuser()
    rc, out = host.run(
        ["loginctl", "show-user", user, "-p", "Linger", "--value"], {}, True
    )
    if rc != 0 or out.strip() != "yes":
        _warn(
            "the timer runs only while you are logged in; "
            "loginctl enable-linger to keep it running"
        )


def uninstall(root: Path, host: Host) -> None:
    d = systemd_user_dir()
    paths = [d / REAPER_SERVICE, d / REAPER_TIMER]
    if not any(p.exists() for p in paths):
        print("not installed")
        return
    host.run(["systemctl", "--user", "disable", "--now", REAPER_TIMER], {}, True)
    for p in paths:
        p.unlink(missing_ok=True)
    _systemctl(host, "daemon-reload")
    print("uninstalled")


def _drift_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.split("=", 1)[0] in DRIFT_KEYS]


def unit_env(text: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for ln in text.splitlines():
        if not (ln.startswith('Environment="') and ln.endswith('"')):
            continue
        name, sep, raw = ln[len('Environment="') : -1].partition("=")
        if sep:
            env[name] = ENV_UNESCAPE_RE.sub(lambda m: m.group(1) or "%", raw)
    return env


def _last_run(rc: int, out: str) -> None:
    if rc != 0:
        print(f"last run: unknown (systemctl show failed, exit {rc})")
        return
    props = dict(ln.partition("=")[::2] for ln in out.splitlines() if "=" in ln)
    cond, asrt = props.get("ConditionResult"), props.get("AssertResult")
    if not props.get("ExecMainExitTimestamp") and cond == asrt == "no":
        print("last run: none yet")
    elif "no" in (cond, asrt):
        _warn("last start was skipped (condition/assert failed); no sweep ran")
    else:
        result = props.get("Result", "unknown")
        print(f"last run: {result} (exit {props.get('ExecMainStatus', '?')})")


def status(root: Path, host: Host, environ: Mapping[str, str]) -> None:
    if not reaper_installed():
        print("not installed")
        return
    d = systemd_user_dir()
    installed = {n: (d / n).read_text() for n in (REAPER_SERVICE, REAPER_TIMER)}
    rc, out = host.run(
        ["systemctl", "--user", "list-timers", REAPER_TIMER, "--all", "--no-pager"],
        {},
        True,
    )
    print(out.rstrip("\n") if out.strip() else f"list-timers failed (exit {rc})")
    show = ["systemctl", "--user", "show", REAPER_SERVICE]
    rc, out = host.run([*show, *(a for p in SHOW_PROPS for a in ("-p", p))], {}, True)
    _last_run(rc, out)
    main = host.common_dir(root).parent
    env = unit_env(installed[REAPER_SERVICE])
    expected = {REAPER_SERVICE: render_service(main, env), REAPER_TIMER: render_timer()}
    stale = any(
        _drift_lines(installed[n]) != _drift_lines(t) for n, t in expected.items()
    )
    print(
        "units: stale; rerun just test::reaper install"
        if stale
        else "units: up to date"
    )
    for name in UNIT_ENV_ALLOW:
        if env.get(name) != (environ.get(name) or None):
            print(f"env: unit {name} differs from this shell's (informational)")
    want = env.get(ENGINE_ID_ENV)
    try:
        got = host.engine_id()
    except SlotError as e:
        _warn(f"this shell's docker is unreachable: {e}")
    else:
        if want != got:
            _warn(
                f"this shell's docker reaches engine {got}, "
                f"the unit was installed for {want or 'no recorded engine'}"
            )
    rc, out = host.run(
        ["journalctl", "--user", "-u", REAPER_SERVICE, "-n", "20", "--no-pager"],
        {},
        True,
    )
    print("-- last 20 log lines --")
    print(out.rstrip("\n") if out.strip() else f"(no journal output, exit {rc})")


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
        elif ns.verb == "install":
            install(root, HOST, os.environ, which=shutil.which)
        elif ns.verb == "uninstall":
            uninstall(root, HOST)
        else:
            status(root, HOST, os.environ)
    except SlotError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
