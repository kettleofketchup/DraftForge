import os
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

import scripts.slots as slots
from scripts.slot_tests._helpers import FakeHost, owner, reserve
from scripts.slots import (
    REAPER_SERVICE,
    REAPER_TIMER,
    SLOT_COUNT,
    SLOT_FILE_REL,
    SlotError,
    done_stale_after_s,
    ensure_slot,
    parse_ts,
    reap_stale,
    stale_after_s,
    status_report,
    systemd_user_dir,
)

MakeWt = Callable[[str], Path]
H = 3600
NOW = 1_000_000.0
DOWN_S3 = ["docker", "compose", "-p", "df-s3", "down", "-v", "--remove-orphans"]


def _reg(h: FakeHost) -> Path:
    return h.common / "df-slots"


def _sweep(h: FakeHost, root: Path) -> list[int]:
    return [a.slot for a in reap_stale(root, h)]


def test_threshold_defaults_to_4h_and_reads_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert stale_after_s() == 4 * H
    monkeypatch.setenv("DF_SLOT_STALE_HOURS", "1.5")
    assert stale_after_s() == 1.5 * H
    for bad in ["x", "0", "-2"]:
        monkeypatch.setenv("DF_SLOT_STALE_HOURS", bad)
        with pytest.raises(SlotError, match="DF_SLOT_STALE_HOURS"):
            stale_after_s()


def test_done_threshold_defaults_to_1h_and_reads_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert done_stale_after_s() == 1 * H
    monkeypatch.setenv("DF_SLOT_DONE_STALE_HOURS", "0.25")
    assert done_stale_after_s() == 0.25 * H
    monkeypatch.setenv("DF_SLOT_DONE_STALE_HOURS", "")
    assert done_stale_after_s() == 1 * H
    for bad in ["x", "0", "-1"]:
        monkeypatch.setenv("DF_SLOT_DONE_STALE_HOURS", bad)
        with pytest.raises(SlotError, match="DF_SLOT_DONE_STALE_HOURS"):
            done_stale_after_s()


def test_done_threshold_is_clamped_to_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DF_SLOT_STALE_HOURS", "0.5")
    monkeypatch.setenv("DF_SLOT_DONE_STALE_HOURS", "2")
    assert done_stale_after_s() == 0.5 * H


def test_empty_stale_env_is_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DF_SLOT_STALE_HOURS", "")
    assert stale_after_s() == 4 * H


def test_reservation_exactly_4h_old_is_kept(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 4 * H))
    assert _sweep(fake_host, me) == []
    assert (_reg(fake_host) / "slot-3").exists()


def test_reservation_just_over_4h_is_reaped(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 4 * H - 1))
    assert _sweep(fake_host, me) == [3]
    assert not (_reg(fake_host) / "slot-3").exists()
    assert fake_host.compose_calls == []


def test_custom_threshold(
    fake_host: FakeHost, make_worktree: MakeWt, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DF_SLOT_STALE_HOURS", "2")
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 3 * H))
    assert _sweep(fake_host, me) == [3]


def test_idle_stack_is_downed_with_scoped_project(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 13 * H))
    fake_host.projects["df-s3"] = [owner(project="df-s3", wd=other)]
    fake_host.container_active["df-s3"] = NOW - 13 * H
    assert _sweep(fake_host, me) == [3]
    assert fake_host.compose_calls == [DOWN_S3]


@pytest.mark.parametrize("n", [10, 11])
@pytest.mark.parametrize("active", [False, True])
def test_two_digit_slot_sweep_respects_activity(
    fake_host: FakeHost, make_worktree: MakeWt, n: int, active: bool
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), n, other, "t", int(NOW - 13 * H))
    project = f"df-s{n}"
    fake_host.projects[project] = [owner(project=project, wd=other)]
    fake_host.container_active[project] = NOW - (H if active else 13 * H)
    assert _sweep(fake_host, me) == ([] if active else [n])
    assert (_reg(fake_host) / f"slot-{n}").exists() is active
    assert fake_host.compose_calls == (
        []
        if active
        else [["docker", "compose", "-p", project, "down", "-v", "--remove-orphans"]]
    )


def test_recently_started_container_protects_slot(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 48 * H))
    fake_host.projects["df-s3"] = [owner(project="df-s3", wd=other)]
    fake_host.container_active["df-s3"] = NOW - 3 * H
    assert _sweep(fake_host, me) == []
    assert fake_host.compose_calls == []
    assert (_reg(fake_host) / "slot-3").exists()


def test_unreadable_container_activity_protects_slot(
    fake_host: FakeHost,
    make_worktree: MakeWt,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 48 * H))
    fake_host.projects["df-s3"] = [owner(project="df-s3", wd=other)]

    def boom(project: str) -> float | None:
        raise SlotError("docker inspect failed")

    monkeypatch.setattr(fake_host, "container_activity", boom)
    assert _sweep(fake_host, me) == []
    assert "docker inspect failed" in capsys.readouterr().err


def test_recent_worktree_activity_protects_slot(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 48 * H))
    fake_host.worktree_active[other] = NOW - 1 * H
    assert _sweep(fake_host, me) == []


def test_containers_with_unknown_activity_are_kept(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", 1)
    fake_host.projects["df-s3"] = [owner(project="df-s3", wd=other)]
    assert _sweep(fake_host, me) == []
    assert fake_host.compose_calls == []


def test_container_working_dir_activity_protects_unreserved_stack(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    fake_host.projects["df-s4"] = [owner(project="df-s4", wd=other)]
    fake_host.container_active["df-s4"] = NOW - 48 * H
    fake_host.worktree_active[other] = NOW - 60
    assert _sweep(fake_host, me) == []


def test_slot0_active_stack_is_never_reaped(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 0, other, "t", int(NOW - 48 * H))
    fake_host.projects["df"] = [owner(wd=other)]
    fake_host.container_active["df"] = NOW - 3 * H
    assert _sweep(fake_host, me) == []
    assert fake_host.compose_calls == []


def test_slot0_idle_stack_is_reaped(fake_host: FakeHost, make_worktree: MakeWt) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 0, other, "t", int(NOW - 48 * H))
    fake_host.projects["df"] = [owner(wd=other)]
    fake_host.container_active["df"] = NOW - 13 * H
    assert _sweep(fake_host, me) == [0]
    assert fake_host.compose_calls[0][3] == "df"


def test_own_slot_and_own_containers_are_skipped(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me = make_worktree("me")
    reserve(_reg(fake_host), 2, me, "t", 1)
    fake_host.projects["df-s5"] = [owner(project="df-s5", wd=me)]
    assert _sweep(fake_host, me) == []
    assert fake_host.compose_calls == []


def test_non_test_stack_in_slot_project_is_skipped(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    fake_host.projects["df"] = [
        owner(wd=other, config_files=("/x/docker/docker-compose.debug.yaml",))
    ]
    assert _sweep(fake_host, me) == []
    assert fake_host.compose_calls == []


def test_failed_down_keeps_reservation(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", 1)
    fake_host.projects["df-s3"] = [owner(project="df-s3", wd=other)]
    fake_host.container_active["df-s3"] = 1
    fake_host.run_outputs.append((1, ""))
    assert _sweep(fake_host, me) == []
    assert (_reg(fake_host) / "slot-3").exists()
    assert "exited 1" in capsys.readouterr().err


def test_notice_names_slot_owner_idle_time_and_source(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 30 * H))
    fake_host.projects["df-s3"] = [owner(project="df-s3", wd=other)]
    fake_host.container_active["df-s3"] = NOW - 20 * H
    fake_host.worktree_active[other] = NOW - 25 * H
    _sweep(fake_host, me)
    err = capsys.readouterr().err
    assert "auto-reaped slot 3 (df-s3)" in err
    assert f"owner {other}" in err
    assert "idle 20.0h > 4h (last activity:" in err
    assert "last activity: containers" in err
    assert "1 container(s) and volumes removed" in err


def test_ensure_reaps_stale_slot_before_allocating(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me = make_worktree("me")
    for n in range(SLOT_COUNT):
        age = 13 * H if n == 6 else H
        reserve(_reg(fake_host), n, make_worktree(f"o{n}"), "t", int(NOW - age))
    env = ensure_slot(me, fake_host)
    assert env.slot == 6
    assert "auto-reaped slot 6 (df-s6)" in capsys.readouterr().err


def test_ensure_with_kept_slot_does_not_sweep(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    ensure_slot(me, fake_host)
    reserve(_reg(fake_host), 7, other, "t", 1)
    fake_host.calls.clear()
    ensure_slot(me, fake_host)
    assert (_reg(fake_host) / "slot-7").exists()
    assert "live_worktrees" not in fake_host.calls
    assert "worktree_heads" not in fake_host.calls


def test_ensure_in_ci_does_not_sweep(
    fake_host: FakeHost, make_worktree: MakeWt, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 7, other, "t", 1)
    ensure_slot(me, fake_host)
    assert (_reg(fake_host) / "slot-7").exists()
    assert not (me / SLOT_FILE_REL).exists()


def test_cli_reap_stale(
    fake_host: FakeHost,
    make_worktree: MakeWt,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, other = make_worktree("a"), make_worktree("other")
    monkeypatch.setattr(slots, "MODULE_ROOT", root)
    monkeypatch.setattr(slots, "REAL_HOST", fake_host)
    monkeypatch.setattr(slots, "_toplevel", lambda cwd: root)
    reserve(_reg(fake_host), 3, other, "t", 1)
    reserve(_reg(fake_host), 4, other, "t", int(NOW))
    assert slots.main(["--root", str(root), "reap", "--stale"]) == 0
    err = capsys.readouterr().err
    assert "auto-reaped slot 3" in err and "slot 4" not in err
    assert slots.main(["--root", str(root), "reap", "--stale"]) == 0
    assert (
        "no slot idle longer than 4h (1h for merged/closed or removed worktrees)"
        in capsys.readouterr().err
    )


def test_cli_reap_needs_exactly_one_target(
    fake_host: FakeHost,
    make_worktree: MakeWt,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = make_worktree("a")
    monkeypatch.setattr(slots, "MODULE_ROOT", root)
    monkeypatch.setattr(slots, "REAL_HOST", fake_host)
    monkeypatch.setattr(slots, "_toplevel", lambda cwd: root)
    assert slots.main(["--root", str(root), "reap"]) == 1
    assert slots.main(["--root", str(root), "reap", "--stale", "df-s3"]) == 1
    assert "either a project or --stale" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-11-06T22:04:14.007176174Z", 1_794_002_654.007176),
        ("2026-11-06 17:04:14.007176174 -0500 EST", 1_794_002_654.007176),
        ("2026-11-06T17:04:14.007176-05:00 some log line", 1_794_002_654.007176),
        ("2026-11-06T22:04:14Z", 1_794_002_654.0),
        ("0001-01-01 00:00:00 +0000 UTC", None),
        ("0001-01-01T00:00:00Z", None),
        ("garbage", None),
        ("", None),
    ],
)
def test_parse_ts(text: str, expected: float | None) -> None:
    got = parse_ts(text)
    if expected is None:
        assert got is None
    else:
        assert got == pytest.approx(expected, abs=1e-3)


def test_unreserved_idle_stack_is_reaped(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    fake_host.projects["df-s4"] = [owner(project="df-s4", wd=other)]
    fake_host.container_active["df-s4"] = NOW - 13 * H
    assert [(a.slot, a.owner) for a in reap_stale(me, fake_host)] == [(4, other)]
    assert fake_host.compose_calls[0][3] == "df-s4"


def test_worktree_activity_reads_git_and_changed_files(tmp_path: Path) -> None:
    wt = tmp_path / "wt"
    wt.mkdir()
    for argv in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(
            ["git", "-C", str(wt), "-c", "user.email=a@b", "-c", "user.name=a", *argv],
            check=True,
        )
    gitdir = wt / ".git"
    for p in [gitdir / "index", gitdir / "HEAD", gitdir / "logs" / "HEAD"]:
        if p.exists():
            os.utime(p, (100, 100))
    (wt / "edited.py").write_text("x")
    os.utime(wt / "edited.py", (5000, 5000))
    assert slots._worktree_activity(wt) == 5000
    assert slots._worktree_activity(tmp_path / "missing") is None


def test_worktree_activity_ignores_index_refresh_but_counts_staged(
    tmp_path: Path,
) -> None:
    wt = tmp_path / "wt"
    wt.mkdir()
    git = ["git", "-C", str(wt), "-c", "user.email=a@b", "-c", "user.name=a"]
    subprocess.run([*git, "init", "-q"], check=True)
    (wt / "kept.py").write_text("x")
    subprocess.run([*git, "add", "kept.py"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)
    gitdir = wt / ".git"
    for p in [wt / "kept.py", gitdir / "HEAD", gitdir / "logs" / "HEAD"]:
        os.utime(p, (100, 100))
    os.utime(gitdir / "index", (9000, 9000))
    assert slots._worktree_activity(wt) == 100
    (wt / "staged.py").write_text("y")
    subprocess.run([*git, "add", "staged.py"], check=True)
    os.utime(wt / "staged.py", (7000, 7000))
    os.utime(gitdir / "index", (9000, 9000))
    assert slots._worktree_activity(wt) == 7000


def test_container_activity_uses_inspect_and_last_log_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs = {
        "ps": "aaa\nbbb\n",
        "inspect": (
            "aaa\ttrue\t2026-11-06 17:04:14.0 -0500 EST\t0001-01-01 00:00:00 +0000 UTC"
            "\tbackend\n"
            "bbb\tfalse\t2026-11-01T00:00:00Z\t2026-11-02T00:00:00Z\tnginx\n"
        ),
    }
    logs = {
        "aaa": "2026-11-07T00:00:00.5Z GET /api/healthz/\n",
        "bbb": "2026-11-08T00:00:00.5Z GET /\n",
    }
    seen: list[list[str]] = []

    def fake_docker(args: list[str]) -> subprocess.CompletedProcess[str]:
        seen.append(args)
        out = logs[args[-1]] if args[0] == "logs" else outputs[args[0]]
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr(slots, "_docker", fake_docker)
    assert slots._container_activity("df-s3") == pytest.approx(
        parse_ts("2026-11-08T00:00:00.5Z")
    )
    assert [a for a in seen if a[0] == "logs"] == [
        ["logs", "--timestamps", "--tail", "1", "aaa"],
        ["logs", "--timestamps", "--tail", "1", "bbb"],
    ]
    assert "label=com.docker.compose.project=df-s3" in seen[0]


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat().replace("+00:00", "Z")


def _fake_stack(
    monkeypatch: pytest.MonkeyPatch,
    *,
    started: float,
    last_log: dict[str, float],
) -> list[str]:
    """Running df-s3 stack; ``last_log`` maps service to its last log line time."""
    services = ["backend", "frontend", "nginx", "redis", "celery-worker"]
    inspect = "".join(
        f"{svc}-id\ttrue\t{_iso(started)}\t0001-01-01T00:00:00Z\t{svc}\n"
        for svc in services
    )
    logged: list[str] = []

    def fake_docker(args: list[str]) -> subprocess.CompletedProcess[str]:
        out = ""
        if args[0] == "ps":
            out = "".join(f"{svc}-id\n" for svc in services)
        elif args[0] == "inspect":
            out = inspect
        elif args[0] == "logs":
            svc = args[-1].removesuffix("-id")
            logged.append(svc)
            if svc in last_log:
                out = f"{_iso(last_log[svc])} some line\n"
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr(slots, "_docker", fake_docker)
    return logged


def _real_activity_sweep(
    fake_host: FakeHost, make_worktree: MakeWt, monkeypatch: pytest.MonkeyPatch
) -> list[int]:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 48 * H))
    fake_host.projects["df-s3"] = [owner(project="df-s3", wd=other)]
    monkeypatch.setattr(fake_host, "container_activity", slots._container_activity)
    return _sweep(fake_host, me)


def test_redis_and_celery_logs_do_not_keep_idle_stack_alive(
    fake_host: FakeHost, make_worktree: MakeWt, monkeypatch: pytest.MonkeyPatch
) -> None:
    logged = _fake_stack(
        monkeypatch,
        started=NOW - 100 * H,
        last_log={
            "backend": NOW - 90 * H,
            "nginx": NOW - 91 * H,
            "redis": NOW - 1 * H,
            "celery-worker": NOW - 2 * H,
        },
    )
    assert slots._container_activity("df-s3") == pytest.approx(NOW - 90 * H)
    assert sorted(set(logged)) == ["backend", "frontend", "nginx"]
    assert _real_activity_sweep(fake_host, make_worktree, monkeypatch) == [3]
    assert fake_host.compose_calls == [DOWN_S3]


def test_fresh_backend_log_keeps_stack_alive(
    fake_host: FakeHost, make_worktree: MakeWt, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_stack(
        monkeypatch,
        started=NOW - 100 * H,
        last_log={"backend": NOW - 1 * H, "redis": NOW - 1 * H},
    )
    assert _real_activity_sweep(fake_host, make_worktree, monkeypatch) == []
    assert fake_host.compose_calls == []


def test_recent_container_restart_keeps_stack_alive(
    fake_host: FakeHost, make_worktree: MakeWt, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_stack(monkeypatch, started=NOW - 2 * H, last_log={})
    assert slots._container_activity("df-s3") == pytest.approx(NOW - 2 * H)
    assert _real_activity_sweep(fake_host, make_worktree, monkeypatch) == []


def test_exited_backend_log_counts_as_activity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    last = NOW - 600
    outputs = {
        "ps": "aaa\n",
        "inspect": (
            f"aaa\tfalse\t{_iso(NOW - 50 * H)}\t0001-01-01T00:00:00Z\tbackend\n"
        ),
        "logs": f"{_iso(last)} GET /api/healthz/\n",
    }

    def fake_docker(args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 0, outputs[args[0]], "")

    monkeypatch.setattr(slots, "_docker", fake_docker)
    assert slots._container_activity("df-s3") == pytest.approx(last)


def test_running_oneoff_keeps_slot(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 4.5 * H))
    fake_host.projects["df-s3"] = [
        owner(project="df-s3", wd=other),
        owner(project="df-s3", oneoff=True, running=True, name="df-s3-backend-run-1"),
    ]
    fake_host.container_active["df-s3"] = NOW - 4.5 * H
    assert _sweep(fake_host, me) == []
    assert fake_host.compose_calls == []
    assert "one-off container df-s3-backend-run-1 is running" in capsys.readouterr().err


def test_containerless_reservation_with_busy_port_is_kept(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 4.5 * H))
    port = slots._ports(3)[0]
    fake_host.ports_busy = {port}
    assert _sweep(fake_host, me) == []
    assert (_reg(fake_host) / "slot-3").exists()
    assert (
        f"port {port} is in use but docker shows no containers for df-s3"
        in capsys.readouterr().err
    )


def test_containerless_reservation_with_free_ports_is_reaped(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 4.5 * H))
    assert _sweep(fake_host, me) == [3]
    assert set(fake_host.probed_ports) == set(slots._ports(3))
    assert not (_reg(fake_host) / "slot-3").exists()


def test_slot_with_containers_is_not_port_checked(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 4.5 * H))
    fake_host.projects["df-s3"] = [owner(project="df-s3", wd=other)]
    fake_host.container_active["df-s3"] = NOW - 4.5 * H
    fake_host.ports_busy = set(slots._ports(3))
    assert _sweep(fake_host, me) == [3]
    assert fake_host.compose_calls == [DOWN_S3]
    assert fake_host.probed_ports == []


def test_engine_mismatch_refuses_before_listing(
    fake_host: FakeHost, make_worktree: MakeWt, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DF_SLOT_REAPER_ENGINE_ID", "a")
    fake_host.engine = "b"
    me = make_worktree("me")
    with pytest.raises(SlotError, match="installed against a"):
        reap_stale(me, fake_host)
    assert "containers" not in fake_host.calls
    assert "all_df_containers" not in fake_host.calls


def test_engine_error_refuses(
    fake_host: FakeHost, make_worktree: MakeWt, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DF_SLOT_REAPER_ENGINE_ID", "engine-a")
    fake_host.engine = None
    me = make_worktree("me")
    with pytest.raises(SlotError, match=r"engine unknown \(fake engine down\)"):
        reap_stale(me, fake_host)
    assert "containers" not in fake_host.calls


def test_engine_match_sweeps(
    fake_host: FakeHost, make_worktree: MakeWt, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DF_SLOT_REAPER_ENGINE_ID", "engine-a")
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, other, "t", int(NOW - 4.5 * H))
    assert _sweep(fake_host, me) == [3]
    assert "engine_id" in fake_host.calls


@pytest.mark.parametrize("value", [None, ""])
def test_engine_unset_or_empty_skips_check(
    value: str | None,
    fake_host: FakeHost,
    make_worktree: MakeWt,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if value is not None:
        monkeypatch.setenv("DF_SLOT_REAPER_ENGINE_ID", value)
    fake_host.engine = None
    me = make_worktree("me")
    assert _sweep(fake_host, me) == []
    assert "engine_id" not in fake_host.calls


def test_status_report_shows_reaper_line(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me = make_worktree("me")
    out = status_report(me, fake_host)
    assert out.endswith("reaper timer: not installed (just test::reaper install)\n")
    d = systemd_user_dir()
    d.mkdir(parents=True)
    (d / REAPER_SERVICE).write_text("x")
    (d / REAPER_TIMER).write_text("x")
    assert status_report(me, fake_host).endswith("reaper timer: installed\n")
    (d / REAPER_TIMER).unlink()
    assert "reaper timer: not installed" in status_report(me, fake_host)
    assert fake_host.compose_calls == [] and fake_host.pr_calls == []
    assert "engine_id" not in fake_host.calls


def test_status_report_idle_hint_names_both_thresholds(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, idle = make_worktree("me"), make_worktree("idle")
    fake_host.clock_value[0] = NOW
    reserve(_reg(fake_host), 3, idle, "t", NOW - 5 * H)
    out = status_report(me, fake_host)
    assert (
        "reservations idle over 4h (1h for merged/closed or removed worktrees) are "
        "reaped on the next allocation or timer sweep" in out
    )
    assert fake_host.compose_calls == [] and fake_host.pr_calls == []
