import os
from collections.abc import Callable
from pathlib import Path

import pytest

import scripts.slot_reaper as slot_reaper
import scripts.slots as slots
from scripts.slot_reaper import (
    captured_env,
    env_line,
    install,
    main_checkout,
    render_service,
    render_timer,
    render_units,
    smoke_argv,
    status,
    uninstall,
    unit_env,
)
from scripts.slot_tests._helpers import FakeHost, owner, reserve
from scripts.slots import (
    ENGINE_ID_FORMAT,
    REAPER_SERVICE,
    REAPER_TIMER,
    SlotError,
    check_root,
    reaper_installed,
    systemd_user_dir,
)

SERVICE_SRV_DF = """[Unit]
Description=DraftForge: free idle test stack slots

[Service]
Type=oneshot
WorkingDirectory=/srv/df
ExecStartPre=/srv/df/.venv/bin/python -c "import scripts.slots as s; s.ENGINE_ID_ENV; s.ENGINE_ID_FORMAT"
ExecStart=/srv/df/.venv/bin/python -m scripts.slots --root /srv/df reap --stale
Environment="PATH=/usr/bin"
Environment="DF_SLOT_REAPER_ENGINE_ID=e1"
Nice=10
TimeoutStartSec=15min
"""

TIMER = """[Unit]
Description=DraftForge: sweep idle test stack slots every 30 minutes

[Timer]
OnBootSec=1h
OnUnitActiveSec=30min
RandomizedDelaySec=2min
Unit=draftforge-slot-reaper.service

[Install]
WantedBy=timers.target
"""


@pytest.fixture
def main_host(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, FakeHost]:
    main = tmp_path_factory.mktemp("df").resolve()
    (main / ".venv" / "bin").mkdir(parents=True)
    (main / ".venv" / "bin" / "python").write_text("")
    return main, FakeHost(main / ".git")


def test_render_service_exact() -> None:
    text = render_service(
        Path("/srv/df"), {"PATH": "/usr/bin", "DF_SLOT_REAPER_ENGINE_ID": "e1"}
    )
    assert text == SERVICE_SRV_DF
    assert (
        "ExecStart=/srv/df/.venv/bin/python -m scripts.slots --root /srv/df reap --stale"
        in text
    )
    assert "WorkingDirectory=/srv/df\n" in text
    assert "ConditionPathExists" not in text


def test_render_service_orders_env_allow_list_then_engine() -> None:
    text = render_service(
        Path("/srv/df"),
        {
            "DF_SLOT_REAPER_ENGINE_ID": "e1",
            "DF_SLOT_DONE_STALE_HOURS": "0.5",
            "DF_SLOT_STALE_HOURS": "2",
            "DOCKER_HOST": "unix:///run/user/1000/podman/podman.sock",
            "PATH": "/usr/bin",
        },
    )
    env = [line for line in text.splitlines() if line.startswith("Environment=")]
    assert env == [
        'Environment="PATH=/usr/bin"',
        'Environment="DOCKER_HOST=unix:///run/user/1000/podman/podman.sock"',
        'Environment="DF_SLOT_STALE_HOURS=2"',
        'Environment="DF_SLOT_DONE_STALE_HOURS=0.5"',
        'Environment="DF_SLOT_REAPER_ENGINE_ID=e1"',
    ]


def test_render_timer_exact() -> None:
    assert render_timer() == TIMER


def test_captured_env_allow_list(main_host: tuple[Path, FakeHost]) -> None:
    main, host = main_host
    environ = {
        "GH_TOKEN": "ghp_secret_one",
        "GITHUB_TOKEN": "ghs_secret_two",
        "HOME": "/home/someone",
        "PATH": "/usr/bin:/bin",
        "DF_SLOT_STALE_HOURS": "",
    }
    assert captured_env(environ, "e1") == {
        "PATH": "/usr/bin:/bin",
        "DF_SLOT_REAPER_ENGINE_ID": "e1",
    }
    with_host = {**environ, "DOCKER_HOST": "tcp://127.0.0.1:2375"}
    assert captured_env(with_host, "e1")["DOCKER_HOST"] == "tcp://127.0.0.1:2375"

    absent = render_units(main, host, environ)[REAPER_SERVICE]
    assert "DOCKER_HOST" not in absent
    present = "".join(render_units(main, host, with_host).values())
    assert 'Environment="DOCKER_HOST=tcp://127.0.0.1:2375"' in present
    for out in (absent, present):
        assert "ghp_secret_one" not in out and "ghs_secret_two" not in out
        assert "GH_TOKEN" not in out and "GITHUB_TOKEN" not in out
        assert "HOME" not in out


def test_env_line_escaping() -> None:
    assert env_line("A", "50%") == 'Environment="A=50%%"'
    assert env_line("A", 'say "hi"') == 'Environment="A=say \\"hi\\""'
    assert env_line("A", "c:\\x") == 'Environment="A=c:\\\\x"'
    assert env_line("A", "$HOME/bin") == 'Environment="A=$HOME/bin"'
    with pytest.raises(SlotError):
        env_line("A", "a\nb")
    with pytest.raises(SlotError):
        env_line("A", "a\x7fb")


@pytest.mark.parametrize("bad", ["/srv/d$f", "/srv/d%f", "/srv/d f", "/srv/d\nf"])
def test_unsafe_main_root_refused(bad: str) -> None:
    host = FakeHost(Path(bad) / ".git")
    with pytest.raises(SlotError, match="cannot hold safely"):
        main_checkout(Path("/wt"), host)


def test_missing_venv_refused(tmp_path_factory: pytest.TempPathFactory) -> None:
    main = tmp_path_factory.mktemp("df").resolve()
    host = FakeHost(main / ".git")
    py = main / ".venv" / "bin" / "python"
    with pytest.raises(SlotError) as e:
        main_checkout(main, host)
    assert str(e.value) == f"{py} not found; run ./dev in {main} first"


def test_main_root_from_worktree_is_common_dir_parent(
    main_host: tuple[Path, FakeHost],
) -> None:
    main, host = main_host
    assert main_checkout(main / ".worktrees" / "feature", host) == main
    service = render_units(main / ".worktrees" / "feature", host, {"PATH": "/bin"})[
        REAPER_SERVICE
    ]
    assert f"WorkingDirectory={main}\n" in service
    assert (
        f"ExecStart={main}/.venv/bin/python -m scripts.slots --root {main} " in service
    )


def test_render_units_records_engine_id(main_host: tuple[Path, FakeHost]) -> None:
    main, host = main_host
    host.engine = "engine-xyz"
    units = render_units(main, host, {"PATH": "/bin"})
    assert set(units) == {REAPER_SERVICE, REAPER_TIMER}
    assert 'Environment="DF_SLOT_REAPER_ENGINE_ID=engine-xyz"' in units[REAPER_SERVICE]
    assert "engine_id" in host.calls
    assert units[REAPER_TIMER] == TIMER


@pytest.fixture
def reaper_cli(
    monkeypatch: pytest.MonkeyPatch, main_host: tuple[Path, FakeHost]
) -> tuple[Path, FakeHost]:
    main, host = main_host
    monkeypatch.setattr(slot_reaper, "check_root", lambda root: None)
    monkeypatch.setattr(slot_reaper, "HOST", host)
    return main, host


def test_cli_render_prints_both_units(
    reaper_cli: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = reaper_cli
    assert slot_reaper.main(["--root", str(main), "render"]) == 0
    out = capsys.readouterr().out
    units = render_units(main, host, os.environ)
    assert out == "".join(f"# {n}\n{t}" for n, t in units.items())
    assert out.index(f"# {REAPER_SERVICE}\n") < out.index(f"# {REAPER_TIMER}\n")
    assert host.compose_calls == []
    assert not systemd_user_dir().exists()


def test_cli_render_slot_error_exits_1(
    reaper_cli: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = reaper_cli
    host.engine = None
    assert slot_reaper.main(["--root", str(main), "render"]) == 1
    assert "fake engine down" in capsys.readouterr().err


def test_cli_status_not_installed(
    reaper_cli: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = reaper_cli
    assert slot_reaper.main(["--root", str(main), "status"]) == 0
    assert capsys.readouterr().out == "not installed\n"
    assert host.compose_calls == []


def test_check_root_matches_main_refusal(
    monkeypatch: pytest.MonkeyPatch,
    make_worktree: Callable[[str], Path],
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    root = make_worktree("a")
    monkeypatch.setattr(slots, "MODULE_ROOT", root)
    monkeypatch.setattr(slots, "_toplevel", lambda cwd: root)
    assert check_root(root) is None
    other = (tmp_path / "elsewhere").resolve()
    want = f"refusing: --root {other} is not this checkout ({root})"
    assert check_root(other) == want
    assert slots.main(["--root", str(other), "status"]) == 2
    assert capsys.readouterr().err == want + "\n"
    assert slot_reaper.main(["--root", str(other), "render"]) == 2
    assert capsys.readouterr().err == want + "\n"


def test_systemd_user_dir_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DF_SYSTEMD_USER_DIR", "/override")
    monkeypatch.setenv("XDG_CONFIG_HOME", "/x")
    monkeypatch.setenv("HOME", "/h")
    assert systemd_user_dir() == Path("/override")
    monkeypatch.delenv("DF_SYSTEMD_USER_DIR")
    assert systemd_user_dir() == Path("/x/systemd/user")
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert systemd_user_dir() == Path("/h/.config/systemd/user")


def test_reaper_installed_needs_both_units() -> None:
    d = systemd_user_dir()
    assert not reaper_installed()
    d.mkdir(parents=True)
    (d / REAPER_SERVICE).write_text("x")
    assert not reaper_installed()
    (d / REAPER_TIMER).write_text("x")
    assert reaper_installed()


def test_slot_env_is_isolated(tmp_path: Path) -> None:
    assert "CI" not in os.environ
    assert systemd_user_dir().is_relative_to(tmp_path)


ENV = {"PATH": "/usr/bin:/bin", "USER": "dev", "GH_TOKEN": "ghp_secret"}
SYSTEMCTL = lambda _: "/usr/bin/systemctl"  # noqa: E731
SHOW_ENV = ["systemctl", "--user", "show-environment"]
CONTEXT = ["docker", "context", "show"]
RELOAD = ["systemctl", "--user", "daemon-reload"]
ENABLE = ["systemctl", "--user", "enable", "--now", REAPER_TIMER]
NEXT = ["systemctl", "--user", "show", REAPER_TIMER, "-p", "NextElapseUSecRealtime"]
NEXT += ["--value"]
LINGER = ["loginctl", "show-user", "dev", "-p", "Linger", "--value"]
DISABLE = ["systemctl", "--user", "disable", "--now", REAPER_TIMER]


def _smoke(main: Path, env: dict[str, str], cmd: list[str]) -> list[str]:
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


def _smokes(main: Path, env: dict[str, str]) -> list[list[str]]:
    return [
        _smoke(main, env, ["docker", "info", "--format", ENGINE_ID_FORMAT]),
        _smoke(main, env, ["git", "-C", str(main), "rev-parse", "--show-toplevel"]),
        _smoke(main, env, ["gh", "auth", "status"]),
    ]


def _queue(
    host: FakeHost,
    main: Path,
    *,
    context: tuple[int, str] | None = (0, "default\n"),
    engine: tuple[int, str] = (0, "engine-a\n"),
    git: tuple[int, str] | None = None,
    gh: tuple[int, str] = (0, "Logged in\n"),
    reload: bool = True,
    linger: str = "yes\n",
) -> None:
    out: list[tuple[int, str]] = [(0, "PATH=/usr/bin\n")]
    if context is not None:
        out.append(context)
    out += [engine, git or (0, f"{main}\n"), gh]
    if reload:
        out.append((0, ""))
    out += [(0, ""), (0, "Sun 2026-11-29 14:30:12 CST\n"), (0, linger)]
    host.run_outputs[:] = out


def _units(main: Path) -> dict[str, str]:
    env = {"PATH": ENV["PATH"], "DF_SLOT_REAPER_ENGINE_ID": "engine-a"}
    return {REAPER_SERVICE: render_service(main, env), REAPER_TIMER: render_timer()}


def _written() -> dict[str, str]:
    d = systemd_user_dir()
    return {n: (d / n).read_text() for n in (REAPER_SERVICE, REAPER_TIMER)}


def test_smoke_argv_shape() -> None:
    assert smoke_argv(Path("/srv/df"), {"A": "1", "B": "x y"}, ["true"]) == [
        "systemd-run",
        "--user",
        "--wait",
        "--pipe",
        "--collect",
        "--quiet",
        "-p",
        "WorkingDirectory=/srv/df",
        "--setenv=A=1",
        "--setenv=B=x y",
        "true",
    ]


def test_install_order_and_files(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    _queue(host, main)
    install(main, host, ENV, which=SYSTEMCTL)
    env = {"PATH": ENV["PATH"], "DF_SLOT_REAPER_ENGINE_ID": "engine-a"}
    assert host.compose_calls == [
        SHOW_ENV,
        CONTEXT,
        *_smokes(main, env),
        RELOAD,
        ENABLE,
        NEXT,
        LINGER,
    ]
    for argv in host.compose_calls[2:5]:
        setenv = sorted(a for a in argv if a.startswith("--setenv="))
        assert setenv == sorted(f"--setenv={k}={v}" for k, v in env.items())
        assert not any("ghp_secret" in a for a in argv)
    assert _written() == _units(main)
    assert _written() == render_units(main, host, ENV)
    out = capsys.readouterr()
    assert (
        "smoke test under systemd: docker engine engine-a ok, git ok, gh ok" in out.out
    )
    assert f"wrote {systemd_user_dir() / REAPER_SERVICE}" in out.out
    assert (
        "installed: next sweep Sun 2026-11-29 14:30:12 CST "
        f"(every 30 min, from {main})" in out.out
    )
    assert out.err == ""


def test_install_with_docker_host_skips_context(
    main_host: tuple[Path, FakeHost],
) -> None:
    main, host = main_host
    environ = {**ENV, "DOCKER_HOST": "unix:///run/podman.sock"}
    _queue(host, main, context=None)
    install(main, host, environ, which=SYSTEMCTL)
    assert CONTEXT not in host.compose_calls
    assert "--setenv=DOCKER_HOST=unix:///run/podman.sock" in host.compose_calls[1]


def test_install_twice_writes_nothing_and_skips_reload(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    _queue(host, main)
    install(main, host, ENV, which=SYSTEMCTL)
    capsys.readouterr()
    host.compose_calls.clear()
    _queue(host, main, reload=False)
    install(main, host, ENV, which=SYSTEMCTL)
    assert RELOAD not in host.compose_calls
    assert ENABLE in host.compose_calls
    out = capsys.readouterr().out
    assert "already installed (unchanged): next sweep Sun 2026-11-29" in out
    assert "wrote " not in out


def test_install_refuses_engine_mismatch_under_systemd(
    main_host: tuple[Path, FakeHost],
) -> None:
    main, host = main_host
    _queue(host, main, engine=(0, "engine-b\n"))
    with pytest.raises(SlotError) as e:
        install(main, host, ENV, which=SYSTEMCTL)
    assert str(e.value) == "under systemd, docker reaches engine-b (expected engine-a)"
    assert not systemd_user_dir().exists() or not any(systemd_user_dir().iterdir())
    assert RELOAD not in host.compose_calls and ENABLE not in host.compose_calls


def test_install_refuses_an_engine_id_that_changes_per_call(
    main_host: tuple[Path, FakeHost],
) -> None:
    main, host = main_host
    host.engine_sequence = ["id-1", "id-2"]
    _queue(host, main)
    with pytest.raises(SlotError, match="different engine identity on every call"):
        install(main, host, ENV, which=SYSTEMCTL)
    assert not reaper_installed()


def test_install_refuses_docker_failure_under_systemd(
    main_host: tuple[Path, FakeHost],
) -> None:
    main, host = main_host
    _queue(host, main, engine=(1, ""))
    with pytest.raises(SlotError, match=r"docker reaches nothing \(exit 1\)"):
        install(main, host, ENV, which=SYSTEMCTL)
    assert not reaper_installed()


@pytest.mark.parametrize("git", [(128, ""), (0, "/somewhere/else\n")])
def test_install_refuses_git_failure_under_systemd(
    main_host: tuple[Path, FakeHost], git: tuple[int, str]
) -> None:
    main, host = main_host
    _queue(host, main, git=git)
    with pytest.raises(SlotError, match="under systemd, git -C"):
        install(main, host, ENV, which=SYSTEMCTL)
    assert not (systemd_user_dir() / REAPER_SERVICE).exists()
    assert not (systemd_user_dir() / REAPER_TIMER).exists()
    assert ENABLE not in host.compose_calls


def test_install_refuses_non_default_context_without_docker_host(
    main_host: tuple[Path, FakeHost],
) -> None:
    main, host = main_host
    _queue(host, main, context=(0, "colima\n"))
    with pytest.raises(SlotError) as e:
        install(main, host, ENV, which=SYSTEMCTL)
    assert str(e.value) == (
        "DOCKER_HOST is unset but the active docker context is colima; "
        "export DOCKER_HOST so the timer reaches the same engine"
    )
    assert host.compose_calls == [SHOW_ENV, CONTEXT]
    assert not reaper_installed()


@pytest.mark.parametrize(
    ("gh", "detail"),
    [
        ((1, "You are not logged into any GitHub hosts.\n"), "You are not logged"),
        ((4, ""), "exit 4"),
    ],
)
def test_install_warns_on_gh_failure_and_installs(
    main_host: tuple[Path, FakeHost],
    capsys: pytest.CaptureFixture[str],
    gh: tuple[int, str],
    detail: str,
) -> None:
    main, host = main_host
    _queue(host, main, gh=gh)
    install(main, host, ENV, which=SYSTEMCTL)
    err = capsys.readouterr().err
    assert f"warning: gh is not authenticated under systemd ({detail}" in err
    assert (
        "the 1h PR fast path will not fire, only the 4h rule and removed worktrees"
        in err
    )
    assert reaper_installed()
    assert ENABLE in host.compose_calls


def test_install_warns_when_no_df_containers_but_reservations(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    reg = host.common / "df-slots"
    reserve(reg, 2, main / ".worktrees" / "a", "t2", 1)
    reserve(reg, 5, main / ".worktrees" / "b", "t5", 1)
    _queue(host, main)
    install(main, host, ENV, which=SYSTEMCTL)
    assert (
        "warning: docker here shows no df containers but 2 slots are reserved; "
        "check DOCKER_HOST points at the engine running the stacks"
    ) in capsys.readouterr().err
    assert reaper_installed()


def test_install_warning_counts_two_digit_slots(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    reg = host.common / "df-slots"
    reserve(reg, 10, main / ".worktrees" / "a", "t10", 1)
    reserve(reg, 11, main / ".worktrees" / "b", "t11", 1)
    _queue(host, main)
    install(main, host, ENV, which=SYSTEMCTL)
    assert (
        "warning: docker here shows no df containers but 2 slots are reserved"
        in capsys.readouterr().err
    )


def test_install_no_warning_with_one_reservation_or_containers(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    reg = host.common / "df-slots"
    reserve(reg, 2, main / ".worktrees" / "a", "t2", 1)
    _queue(host, main)
    install(main, host, ENV, which=SYSTEMCTL)
    reserve(reg, 5, main / ".worktrees" / "b", "t5", 1)
    host.projects["df-s5"] = [owner(project="df-s5")]
    _queue(host, main, reload=False)
    install(main, host, ENV, which=SYSTEMCTL)
    assert "shows no df containers" not in capsys.readouterr().err


def test_install_refuses_in_ci_env(
    main_host: tuple[Path, FakeHost],
) -> None:
    main, host = main_host
    with pytest.raises(SlotError, match="not available in CI"):
        install(main, host, {**ENV, "CI": "1"}, which=SYSTEMCTL)
    assert host.compose_calls == []
    assert "engine_id" not in host.calls
    assert not reaper_installed()


def test_install_refuses_under_github_actions(
    main_host: tuple[Path, FakeHost], monkeypatch: pytest.MonkeyPatch
) -> None:
    main, host = main_host
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with pytest.raises(SlotError, match="not available in CI"):
        install(main, host, ENV, which=SYSTEMCTL)
    assert host.compose_calls == []


def test_install_empty_ci_is_not_ci(main_host: tuple[Path, FakeHost]) -> None:
    main, host = main_host
    _queue(host, main)
    install(main, host, {**ENV, "CI": ""}, which=SYSTEMCTL)
    assert reaper_installed()


NO_SYSTEMD = (
    "systemd user manager not available; the slot reaper timer needs "
    "systemctl --user (no cron fallback)"
)


def test_install_without_systemd_fails_with_no_cron_message(
    main_host: tuple[Path, FakeHost],
) -> None:
    main, host = main_host
    with pytest.raises(SlotError) as e:
        install(main, host, ENV, which=lambda _: None)
    assert str(e.value) == NO_SYSTEMD
    assert host.compose_calls == []

    host.run_outputs[:] = [(1, "")]
    with pytest.raises(SlotError) as e:
        install(main, host, ENV, which=SYSTEMCTL)
    assert str(e.value) == NO_SYSTEMD
    assert host.compose_calls == [SHOW_ENV]
    assert "engine_id" not in host.calls
    assert not reaper_installed()


def test_install_enable_failure_raises(main_host: tuple[Path, FakeHost]) -> None:
    main, host = main_host
    _queue(host, main)
    host.run_outputs[6] = (1, "")
    with pytest.raises(SlotError, match="enable --now"):
        install(main, host, ENV, which=SYSTEMCTL)


@pytest.mark.parametrize("linger", ["no\n", ""])
def test_install_warns_when_linger_off(
    main_host: tuple[Path, FakeHost],
    capsys: pytest.CaptureFixture[str],
    linger: str,
) -> None:
    main, host = main_host
    _queue(host, main, linger=linger)
    install(main, host, ENV, which=SYSTEMCTL)
    assert (
        "warning: the timer runs only while you are logged in; "
        "loginctl enable-linger to keep it running"
    ) in capsys.readouterr().err
    assert host.compose_calls[-1] == LINGER


def test_install_linger_on_is_quiet(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    _queue(host, main)
    install(main, host, ENV, which=SYSTEMCTL)
    assert "linger" not in capsys.readouterr().err


def test_uninstall_absent_is_noop(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    uninstall(main, host)
    assert host.compose_calls == []
    assert capsys.readouterr().out == "not installed\n"


@pytest.mark.parametrize("disable_rc", [0, 5])
def test_uninstall_removes_and_reloads(
    main_host: tuple[Path, FakeHost],
    capsys: pytest.CaptureFixture[str],
    disable_rc: int,
) -> None:
    main, host = main_host
    _queue(host, main)
    install(main, host, ENV, which=SYSTEMCTL)
    capsys.readouterr()
    host.compose_calls.clear()
    host.run_outputs[:] = [(disable_rc, ""), (0, "")]
    uninstall(main, host)
    assert host.compose_calls == [DISABLE, RELOAD]
    assert not (systemd_user_dir() / REAPER_SERVICE).exists()
    assert not (systemd_user_dir() / REAPER_TIMER).exists()
    assert capsys.readouterr().out == "uninstalled\n"
    host.compose_calls.clear()
    uninstall(main, host)
    assert host.compose_calls == []


def test_uninstall_partial_install_removes_remaining_file(
    main_host: tuple[Path, FakeHost],
) -> None:
    main, host = main_host
    d = systemd_user_dir()
    d.mkdir(parents=True)
    (d / REAPER_TIMER).write_text("x")
    uninstall(main, host)
    assert host.compose_calls == [DISABLE, RELOAD]
    assert not (d / REAPER_TIMER).exists()


def test_cli_install_and_uninstall(
    reaper_cli: tuple[Path, FakeHost],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main, host = reaper_cli
    monkeypatch.setattr(slot_reaper.shutil, "which", SYSTEMCTL)
    monkeypatch.setenv("USER", "dev")
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    _queue(host, main)
    assert slot_reaper.main(["--root", str(main), "install"]) == 0
    assert reaper_installed()
    host.run_outputs[:] = []
    assert slot_reaper.main(["--root", str(main), "uninstall"]) == 0
    assert not reaper_installed()
    assert capsys.readouterr().out.endswith("uninstalled\n")


def test_cli_install_refusal_exits_1(
    reaper_cli: tuple[Path, FakeHost],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main, _ = reaper_cli
    monkeypatch.setattr(slot_reaper.shutil, "which", lambda _: None)
    assert slot_reaper.main(["--root", str(main), "install"]) == 1
    assert "no cron fallback" in capsys.readouterr().err


LIST_TIMERS = [
    "systemctl",
    "--user",
    "list-timers",
    REAPER_TIMER,
    "--all",
    "--no-pager",
]
SHOW_SERVICE = ["systemctl", "--user", "show", REAPER_SERVICE]
for _p in (
    "Result",
    "ExecMainStatus",
    "ExecMainExitTimestamp",
    "ConditionResult",
    "AssertResult",
):
    SHOW_SERVICE += ["-p", _p]
JOURNAL = ["journalctl", "--user", "-u", REAPER_SERVICE, "-n", "20", "--no-pager"]
TIMERS_OUT = (
    "NEXT LEFT LAST PASSED UNIT\nSun 12min Sun 17min draftforge-slot-reaper.timer\n"
)
RAN_OK = (
    "Result=success\nExecMainStatus=0\n"
    "ExecMainExitTimestamp=Sun 2026-11-29 14:00:05 CST\n"
    "ConditionResult=yes\nAssertResult=yes\n"
)
STATUS_ENV = {"PATH": "/usr/bin:/bin", "DF_SLOT_STALE_HOURS": "2"}


def _write_units(
    main: Path, env: dict[str, str], edit: tuple[str, str] = ("", "")
) -> None:
    d = systemd_user_dir()
    d.mkdir(parents=True, exist_ok=True)
    units = {REAPER_SERVICE: render_service(main, env), REAPER_TIMER: render_timer()}
    for name, text in units.items():
        (d / name).write_text(text.replace(*edit) if edit[0] else text)


def _status(
    host: FakeHost,
    main: Path,
    capsys: pytest.CaptureFixture[str],
    environ: dict[str, str] = STATUS_ENV,
    show: str = RAN_OK,
) -> tuple[str, str]:
    host.run_outputs[:] = [(0, TIMERS_OUT), (0, show), (0, "auto-reaped slot 4\n")]
    status(main, host, environ)
    assert host.compose_calls == [LIST_TIMERS, SHOW_SERVICE, JOURNAL]
    out = capsys.readouterr()
    return out.out, out.err


def _unit_env(engine: str = "engine-a") -> dict[str, str]:
    return {**STATUS_ENV, "DF_SLOT_REAPER_ENGINE_ID": engine}


def test_status_not_installed(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    status(main, host, STATUS_ENV)
    assert capsys.readouterr().out == "not installed\n"
    assert host.compose_calls == [] and "engine_id" not in host.calls


def test_status_up_to_date(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    host.engine = "engine-a"
    _write_units(main, _unit_env())
    out, err = _status(host, main, capsys)
    assert out == (
        TIMERS_OUT
        + "last run: success (exit 0)\n"
        + "units: up to date\n"
        + "-- last 20 log lines --\n"
        + "auto-reaped slot 4\n"
    )
    assert err == ""


def test_status_stale_on_execstart_change(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    host.engine = "engine-a"
    _write_units(main, _unit_env(), ("reap --stale", "reap"))
    out, _ = _status(host, main, capsys)
    assert "units: stale; rerun just test::reaper install\n" in out
    assert "env:" not in out


def test_status_stale_on_timer_schedule_change(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    host.engine = "engine-a"
    _write_units(main, _unit_env(), ("OnUnitActiveSec=30min", "OnUnitActiveSec=1h"))
    out, _ = _status(host, main, capsys)
    assert "units: stale; rerun just test::reaper install\n" in out


def test_status_env_diff_is_informational(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    host.engine = "engine-a"
    _write_units(main, _unit_env())
    shell = {"PATH": "/opt/bin:/usr/bin", "DF_SLOT_STALE_HOURS": "3"}
    out, err = _status(host, main, capsys, environ=shell)
    assert "units: up to date\n" in out and "stale" not in out
    assert "env: unit PATH differs from this shell's (informational)\n" in out
    assert (
        "env: unit DF_SLOT_STALE_HOURS differs from this shell's (informational)\n"
        in out
    )
    assert "DOCKER_HOST" not in out and err == ""


def test_status_env_set_only_in_shell_is_reported(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    host.engine = "engine-a"
    _write_units(main, _unit_env())
    shell = {**STATUS_ENV, "DOCKER_HOST": "unix:///run/podman.sock"}
    out, _ = _status(host, main, capsys, environ=shell)
    assert "env: unit DOCKER_HOST differs from this shell's (informational)\n" in out


def test_status_condition_skipped_warns(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    host.engine = "engine-a"
    _write_units(main, _unit_env())
    skipped = RAN_OK.replace("ConditionResult=yes", "ConditionResult=no").replace(
        "Result=success", "Result=exec-condition"
    )
    out, err = _status(host, main, capsys, show=skipped)
    assert "last run:" not in out
    assert (
        "warning: last start was skipped (condition/assert failed); no sweep ran" in err
    )


def test_status_never_run_is_not_a_skip(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    host.engine = "engine-a"
    _write_units(main, _unit_env())
    never = (
        "Result=success\nExecMainStatus=0\nExecMainExitTimestamp=\n"
        "ConditionResult=no\nAssertResult=no\n"
    )
    out, err = _status(host, main, capsys, show=never)
    assert "last run: none yet\n" in out and err == ""


def test_status_failed_run_reports_exit(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    host.engine = "engine-a"
    _write_units(main, _unit_env())
    failed = RAN_OK.replace("Result=success", "Result=exit-code").replace(
        "ExecMainStatus=0", "ExecMainStatus=1"
    )
    out, _ = _status(host, main, capsys, show=failed)
    assert "last run: exit-code (exit 1)\n" in out


def test_status_engine_mismatch_warns(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    host.engine = "engine-b"
    _write_units(main, _unit_env("engine-a"))
    out, err = _status(host, main, capsys)
    assert (
        "warning: this shell's docker reaches engine engine-b, "
        "the unit was installed for engine-a" in err
    )
    assert "units: up to date\n" in out


def test_status_engine_unreachable_warns(
    main_host: tuple[Path, FakeHost], capsys: pytest.CaptureFixture[str]
) -> None:
    main, host = main_host
    host.engine = None
    _write_units(main, _unit_env())
    out, err = _status(host, main, capsys)
    assert "warning: this shell's docker is unreachable: fake engine down" in err
    assert out.endswith("-- last 20 log lines --\nauto-reaped slot 4\n")


def test_unit_env_round_trips_escaping() -> None:
    env = {"PATH": 'a"b\\c%d$HOME', "DF_SLOT_REAPER_ENGINE_ID": "e1"}
    assert unit_env(render_service(Path("/srv/df"), env)) == env


def test_cli_status_installed(
    reaper_cli: tuple[Path, FakeHost],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main, host = reaper_cli
    host.engine = "engine-a"
    for k in ("DOCKER_HOST", "DF_SLOT_DONE_STALE_HOURS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("PATH", STATUS_ENV["PATH"])
    monkeypatch.setenv("DF_SLOT_STALE_HOURS", "2")
    _write_units(main, _unit_env())
    host.run_outputs[:] = [(0, TIMERS_OUT), (0, RAN_OK), (0, "")]
    assert slot_reaper.main(["--root", str(main), "status"]) == 0
    out = capsys.readouterr().out
    assert "units: up to date\n" in out and "env:" not in out
