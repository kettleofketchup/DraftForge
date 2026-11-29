import os
from collections.abc import Callable
from pathlib import Path

import pytest

import scripts.slot_reaper as slot_reaper
import scripts.slots as slots
from scripts.slot_reaper import (
    captured_env,
    env_line,
    main_checkout,
    render_service,
    render_timer,
    render_units,
)
from scripts.slot_tests._helpers import FakeHost
from scripts.slots import (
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


@pytest.mark.parametrize("verb", ["install", "uninstall", "status"])
def test_cli_unwired_verbs_exit_1(
    reaper_cli: tuple[Path, FakeHost],
    capsys: pytest.CaptureFixture[str],
    verb: str,
) -> None:
    main, _ = reaper_cli
    assert slot_reaper.main(["--root", str(main), verb]) == 1
    assert "not implemented" in capsys.readouterr().err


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
