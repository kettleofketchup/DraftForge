import fcntl
import os
from collections.abc import Callable
from pathlib import Path

import pytest

from scripts import slots
from scripts.slot_tests._helpers import FakeHost, owner, reserve
from scripts.slots import (
    FastPathInfo,
    PrInfo,
    PrLookup,
    Reservation,
    SlotError,
    StaleSlot,
    WorktreeHead,
)

MakeWt = Callable[[str], Path]
H = 3600
NOW = 1_000_000.0
DOWN_S3 = ["docker", "compose", "-p", "df-s3", "down", "-v", "--remove-orphans"]

WT = Path("/x/wt-a")
WT2 = Path("/x/wt-b")
HEAD = "a" * 40
OID = "b" * 40


def _fast(
    live: set[Path] | None = None,
    heads: dict[Path, WorktreeHead] | None = None,
    lookups: dict[str, PrLookup] | None = None,
) -> FastPathInfo:
    return FastPathInfo(
        live=frozenset(live or ()), heads=heads or {}, lookups=lookups or {}
    )


def _branch_fast(*prs: PrInfo, error: str | None = None) -> FastPathInfo:
    return _fast(
        {WT}, {WT: WorktreeHead("feat/x", HEAD)}, {"feat/x": PrLookup(prs, error)}
    )


def test_gone_when_not_live_and_no_activity(fake_host: FakeHost) -> None:
    assert slots._path_done(WT, _fast(), fake_host) == "worktree removed"  # type: ignore[arg-type]


def test_not_live_with_activity_is_not_gone(fake_host: FakeHost) -> None:
    fake_host.worktree_active[WT] = 1.0
    assert slots._path_done(WT, _fast(), fake_host) is None  # type: ignore[arg-type]


def test_missing_dir_still_listed_live_is_not_gone(fake_host: FakeHost) -> None:
    fast = _fast({WT}, {WT: WorktreeHead(None, HEAD)})
    assert slots._path_done(WT, fast, fake_host) is None  # type: ignore[arg-type]


def test_merged_same_head(fake_host: FakeHost) -> None:
    fast = _branch_fast(PrInfo("merged", HEAD))
    assert slots._path_done(WT, fast, fake_host) == "PR merged"  # type: ignore[arg-type]
    assert "is_ancestor" not in fake_host.calls


def test_merged_descendant_head_is_done(fake_host: FakeHost) -> None:
    fake_host.ancestors[(HEAD, OID)] = True
    fast = _branch_fast(PrInfo("merged", OID))
    assert slots._path_done(WT, fast, fake_host) == "PR merged"  # type: ignore[arg-type]
    assert "is_ancestor" in fake_host.calls


def test_merged_not_ancestor_is_not_done(fake_host: FakeHost) -> None:
    fake_host.ancestors[(HEAD, OID)] = False
    fast = _branch_fast(PrInfo("merged", OID))
    assert slots._path_done(WT, fast, fake_host) is None  # type: ignore[arg-type]


def test_unknown_ancestry_is_not_done(fake_host: FakeHost) -> None:
    fake_host.ancestors[(HEAD, OID)] = None
    fast = _branch_fast(PrInfo("merged", OID))
    assert slots._path_done(WT, fast, fake_host) is None  # type: ignore[arg-type]


def test_closed_same_head(fake_host: FakeHost) -> None:
    fast = _branch_fast(PrInfo("closed", HEAD))
    assert slots._path_done(WT, fast, fake_host) == "PR closed"  # type: ignore[arg-type]


def test_open_pr(fake_host: FakeHost) -> None:
    fast = _branch_fast(PrInfo("open", HEAD))
    assert slots._path_done(WT, fast, fake_host) is None  # type: ignore[arg-type]


def test_open_and_merged_is_not_done(fake_host: FakeHost) -> None:
    fast = _branch_fast(PrInfo("merged", HEAD), PrInfo("open", OID))
    assert slots._path_done(WT, fast, fake_host) is None  # type: ignore[arg-type]


def test_merged_beats_closed(fake_host: FakeHost) -> None:
    fast = _branch_fast(PrInfo("closed", HEAD), PrInfo("merged", HEAD))
    assert slots._path_done(WT, fast, fake_host) == "PR merged"  # type: ignore[arg-type]


def test_unmatched_merged_does_not_beat_matching_closed(fake_host: FakeHost) -> None:
    fake_host.ancestors[(HEAD, OID)] = False
    fast = _branch_fast(PrInfo("merged", OID), PrInfo("closed", HEAD))
    assert slots._path_done(WT, fast, fake_host) == "PR closed"  # type: ignore[arg-type]


def test_no_prs_is_not_done(fake_host: FakeHost) -> None:
    assert slots._path_done(WT, _branch_fast(), fake_host) is None  # type: ignore[arg-type]


def test_failed_lookup_is_not_done(fake_host: FakeHost) -> None:
    fast = _branch_fast(PrInfo("merged", HEAD), error="exit 4")
    assert slots._path_done(WT, fast, fake_host) is None  # type: ignore[arg-type]


def test_missing_lookup_is_not_done(fake_host: FakeHost) -> None:
    fast = _fast({WT}, {WT: WorktreeHead("feat/x", HEAD)})
    assert slots._path_done(WT, fast, fake_host) is None  # type: ignore[arg-type]


@pytest.mark.parametrize("branch", [None, "", "main", "master"])
def test_detached_and_main_are_not_done(
    fake_host: FakeHost, branch: str | None
) -> None:
    lookups = {
        b: PrLookup((PrInfo("merged", HEAD),), None) for b in ("main", "master", "")
    }
    fast = _fast({WT}, {WT: WorktreeHead(branch, HEAD)}, lookups)
    assert slots._lookup_branch(WT, fast) is None
    assert slots._path_done(WT, fast, fake_host) is None  # type: ignore[arg-type]


def test_lookup_branch_requires_live_and_head() -> None:
    heads = {WT: WorktreeHead("feat/x", HEAD), WT2: WorktreeHead("feat/y", None)}
    assert slots._lookup_branch(WT, _fast({WT, WT2}, heads)) == "feat/x"
    assert slots._lookup_branch(WT, _fast({WT2}, heads)) is None
    assert slots._lookup_branch(WT2, _fast({WT, WT2}, heads)) is None


def test_owners_done_requires_every_path(fake_host: FakeHost) -> None:
    gone = Path("/x/gone")
    gone2 = Path("/x/gone2")
    heads = {WT: WorktreeHead("feat/x", HEAD), WT2: WorktreeHead("feat/y", HEAD)}
    fast = _fast(
        {WT, WT2},
        heads,
        {
            "feat/x": PrLookup((PrInfo("merged", HEAD),), None),
            "feat/y": PrLookup((PrInfo("open", HEAD),), None),
        },
    )
    h = fake_host
    assert slots._owners_done({WT, WT2}, fast, h) is None  # type: ignore[arg-type]
    assert slots._owners_done({WT, gone}, fast, h) == "PR merged"  # type: ignore[arg-type]
    assert slots._owners_done({gone, gone2}, fast, h) == "worktree removed"  # type: ignore[arg-type]
    assert slots._owners_done(set(), fast, h) is None  # type: ignore[arg-type]


def test_owners_done_closed_beats_removed(fake_host: FakeHost) -> None:
    fast = _branch_fast(PrInfo("closed", HEAD))
    assert slots._owners_done({WT, Path("/x/gone")}, fast, fake_host) == "PR closed"  # type: ignore[arg-type]


def test_owner_paths_combines_reservation_and_working_dirs() -> None:
    res = Reservation(slot=3, owner=WT, token="t", last_used=0)
    owners = [owner(wd=WT2), owner(wd=None), owner(wd=WT)]
    assert slots._owner_paths(res, owners) == {WT, WT2}
    assert slots._owner_paths(None, owners) == {WT, WT2}
    assert slots._owner_paths(None, [owner(wd=None)]) == set()


def _reg(h: FakeHost) -> Path:
    return h.common / "df-slots"


def _locked(h: FakeHost, root: Path, fast: FastPathInfo | None) -> list[StaleSlot]:
    reg = _reg(h)
    with slots.registry_lock(reg):
        return slots._reap_stale_locked(root, h, reg, fast)  # type: ignore[arg-type]


def _done_fast(wt: Path, *prs: PrInfo, error: str | None = None) -> FastPathInfo:
    return _fast(
        {wt}, {wt: WorktreeHead("feat/x", HEAD)}, {"feat/x": PrLookup(prs, error)}
    )


def _idle_stack(h: FakeHost, wt: Path, hours: float) -> None:
    reserve(_reg(h), 3, wt, "t", int(NOW - hours * H))
    h.projects["df-s3"] = [owner(project="df-s3", wd=wt)]
    h.container_active["df-s3"] = NOW - hours * H


def test_merged_pr_slot_reaped_at_1_5h(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    _idle_stack(fake_host, other, 1.5)
    out = _locked(fake_host, me, _done_fast(other, PrInfo("merged", HEAD)))
    assert [s.slot for s in out] == [3]
    assert out[0].reason == "PR merged"
    assert out[0].threshold_s == 1 * H
    assert fake_host.compose_calls == [DOWN_S3]
    assert not (_reg(fake_host) / "slot-3").exists()
    err = capsys.readouterr().err
    assert (
        f"auto-reaped slot 3 (df-s3), owner {other}: "
        "idle 1.5h > 1h (PR merged) (last activity:" in err
    )
    assert err.rstrip().endswith("; 1 container(s) and volumes removed")


def test_closed_pr_slot_reaped_with_closed_reason(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    _idle_stack(fake_host, other, 1.5)
    out = _locked(fake_host, me, _done_fast(other, PrInfo("closed", HEAD)))
    assert [(s.slot, s.reason) for s in out] == [(3, "PR closed")]
    assert "idle 1.5h > 1h (PR closed) (last activity:" in capsys.readouterr().err


def test_open_pr_slot_kept_at_1_5h(fake_host: FakeHost, make_worktree: MakeWt) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    _idle_stack(fake_host, other, 1.5)
    assert _locked(fake_host, me, _done_fast(other, PrInfo("open", HEAD))) == []
    assert fake_host.compose_calls == []
    assert (_reg(fake_host) / "slot-3").exists()


@pytest.mark.parametrize(("hours", "reaped"), [(1.5, False), (4.5, True)])
def test_failed_lookup_kept_at_1_5h_reaped_at_4_5h_without_parenthetical(
    hours: float,
    reaped: bool,
    fake_host: FakeHost,
    make_worktree: MakeWt,
    capsys: pytest.CaptureFixture[str],
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    _idle_stack(fake_host, other, hours)
    out = _locked(fake_host, me, _done_fast(other, error="exit 4"))
    assert [s.slot for s in out] == ([3] if reaped else [])
    if reaped:
        assert out[0].reason is None
        assert out[0].threshold_s == 4 * H
        assert "idle 4.5h > 4h (last activity:" in capsys.readouterr().err


def test_removed_worktree_reaped_with_reason(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me = make_worktree("me")
    gone = Path("/x/removed-wt")
    reserve(_reg(fake_host), 3, gone, "t", int(NOW - 1.5 * H))
    out = _locked(fake_host, me, _fast({me}))
    assert [(s.slot, s.reason) for s in out] == [(3, "worktree removed")]
    assert (
        f"owner {gone}: idle 1.5h > 1h (worktree removed) (last activity: reservation)"
        in capsys.readouterr().err
    )


def test_unreserved_stack_with_removed_working_dir_is_done(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me = make_worktree("me")
    gone = Path("/x/removed-wt")
    fake_host.projects["df-s3"] = [owner(project="df-s3", wd=gone)]
    fake_host.container_active["df-s3"] = NOW - 1.5 * H
    out = _locked(fake_host, me, _fast({me}))
    assert [(s.slot, s.reason, s.owner) for s in out] == [(3, "worktree removed", gone)]
    assert fake_host.compose_calls == [DOWN_S3]
    assert "idle 1.5h > 1h (worktree removed) (last activity: containers)" in (
        capsys.readouterr().err
    )


def test_unreserved_stack_without_working_dir_is_never_done(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me = make_worktree("me")
    fake_host.projects["df-s3"] = [owner(project="df-s3", wd=None)]
    fake_host.container_active["df-s3"] = NOW - 1.5 * H
    assert _locked(fake_host, me, _fast({me})) == []
    assert fake_host.compose_calls == []


def test_recent_activity_with_merged_pr_kept(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    _idle_stack(fake_host, other, 1.5)
    fake_host.worktree_active[other] = NOW - 0.5 * H
    assert _locked(fake_host, me, _done_fast(other, PrInfo("merged", HEAD))) == []
    assert fake_host.compose_calls == []


def test_own_worktree_and_non_test_compose_with_merged_pr_kept(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    reserve(_reg(fake_host), 3, me, "t", int(NOW - 1.5 * H))
    fake_host.projects["df-s3"] = [owner(project="df-s3", wd=me)]
    fake_host.container_active["df-s3"] = NOW - 1.5 * H
    fake_host.projects["df-s4"] = [
        owner(
            project="df-s4",
            wd=other,
            config_files=("/x/docker/docker-compose.debug.yaml",),
        )
    ]
    fake_host.container_active["df-s4"] = NOW - 1.5 * H
    fast = _fast(
        {me, other},
        {me: WorktreeHead("feat/x", HEAD), other: WorktreeHead("feat/x", HEAD)},
        {"feat/x": PrLookup((PrInfo("merged", HEAD),), None)},
    )
    assert _locked(fake_host, me, fast) == []
    assert fake_host.compose_calls == []


def test_unreadable_activity_with_merged_pr_kept(
    fake_host: FakeHost,
    make_worktree: MakeWt,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    _idle_stack(fake_host, other, 1.5)

    def boom(project: str) -> float | None:
        raise SlotError("docker inspect failed")

    monkeypatch.setattr(fake_host, "container_activity", boom)
    assert _locked(fake_host, me, _done_fast(other, PrInfo("merged", HEAD))) == []
    assert fake_host.compose_calls == []
    assert "slot 3: not reaping, activity unknown: docker inspect failed" in (
        capsys.readouterr().err
    )


def test_fast_none_keeps_old_behaviour(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    _idle_stack(fake_host, other, 1.5)
    assert _locked(fake_host, me, None) == []
    assert fake_host.compose_calls == []
    assert "is_ancestor" not in fake_host.calls
    _idle_stack(fake_host, other, 4.5)
    out = _locked(fake_host, me, None)
    assert [(s.slot, s.reason, s.threshold_s) for s in out] == [(3, None, 4 * H)]
    assert "idle 4.5h > 4h (last activity:" in capsys.readouterr().err


MERGED = PrLookup((PrInfo("merged", HEAD),), None)


def _slot(
    h: FakeHost,
    n: int,
    wt: Path,
    hours: float,
    head: WorktreeHead | None = WorktreeHead("feat/x", HEAD),
    config_files: tuple[str, ...] = ("/x/docker/docker-compose.test.yaml",),
) -> None:
    project = slots._project(n)
    reserve(_reg(h), n, wt, "t", int(NOW - hours * H))
    h.projects[project] = [owner(project=project, wd=wt, config_files=config_files)]
    h.container_active[project] = NOW - hours * H
    if head is not None:
        h.heads[wt] = head


def _sweep(h: FakeHost, root: Path) -> list[StaleSlot]:
    return slots.reap_stale(root, h)  # type: ignore[arg-type]


def _assert_unlocked(h: FakeHost) -> None:
    fd = os.open(_reg(h) / ".lock", os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def test_lookup_never_runs_under_registry_lock(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    _slot(fake_host, 3, other, 1.5)
    fake_host.prs["feat/x"] = MERGED
    fake_host.on_pr_lookup = lambda b: _assert_unlocked(fake_host)
    out = _sweep(fake_host, me)
    assert [(s.slot, s.reason) for s in out] == [(3, "PR merged")]
    assert fake_host.pr_calls == ["feat/x"]


def test_budget_stops_later_lookups(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me, a, b = make_worktree("me"), make_worktree("a"), make_worktree("b")
    _slot(fake_host, 3, a, 1.5, WorktreeHead("a", HEAD))
    _slot(fake_host, 4, b, 1.5, WorktreeHead("b", HEAD))
    fake_host.prs = {"a": MERGED, "b": MERGED}

    def advance(branch: str) -> None:
        fake_host.clock_value[0] += 25

    fake_host.on_pr_lookup = advance
    out = _sweep(fake_host, me)
    assert fake_host.pr_calls == ["a"]
    assert [s.slot for s in out] == [3]
    assert (_reg(fake_host) / "slot-4").exists()
    err = capsys.readouterr().err
    assert "fast path: PR lookup budget (20s) spent; 1 branch(es) not checked" in err


def test_lookup_timeout_is_clamped_to_remaining_budget(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me = make_worktree("me")
    for n, name in ((3, "a"), (4, "b"), (5, "c")):
        _slot(fake_host, n, make_worktree(name), 1.5, WorktreeHead(name, HEAD))
        fake_host.prs[name] = MERGED

    def advance(branch: str) -> None:
        fake_host.clock_value[0] += 15

    fake_host.on_pr_lookup = advance
    out = _sweep(fake_host, me)
    assert fake_host.pr_timeouts == [("a", 10.0), ("b", 5.0)]
    assert [s.slot for s in out] == [3, 4]
    assert "1 branch(es) not checked" in capsys.readouterr().err


@pytest.mark.parametrize("error", [None, "exit 4"])
def test_lookup_memoized_per_branch(
    error: str | None,
    fake_host: FakeHost,
    make_worktree: MakeWt,
    capsys: pytest.CaptureFixture[str],
) -> None:
    me, a, b = make_worktree("me"), make_worktree("a"), make_worktree("b")
    _slot(fake_host, 3, a, 1.5)
    _slot(fake_host, 4, b, 1.5)
    fake_host.prs["feat/x"] = PrLookup(MERGED.prs, error)
    out = _sweep(fake_host, me)
    assert fake_host.pr_calls == ["feat/x"]
    err = capsys.readouterr().err
    if error is None:
        assert [s.slot for s in out] == [3, 4]
    else:
        assert out == []
        assert err.count("fast path: PR lookup failed for feat/x: exit 4") == 1


def test_activity_between_phases_vetoes(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    _slot(fake_host, 3, other, 1.5)
    fake_host.prs["feat/x"] = MERGED

    def touch(branch: str) -> None:
        fake_host.worktree_active[other] = NOW

    fake_host.on_pr_lookup = touch
    assert _sweep(fake_host, me) == []
    assert fake_host.pr_calls == ["feat/x"]
    assert fake_host.compose_calls == []


def test_no_lookup_for_recent_slot0_or_past_normal(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me, live, old = make_worktree("me"), make_worktree("live"), make_worktree("old")
    _slot(fake_host, 0, live, 1 / 6)
    _slot(fake_host, 3, old, 4.5)
    fake_host.prs["feat/x"] = MERGED
    out = _sweep(fake_host, me)
    assert fake_host.pr_calls == []
    assert [(s.slot, s.reason) for s in out] == [(3, None)]
    err = capsys.readouterr().err
    assert "idle 4.5h > 4h (last activity:" in err
    assert "(PR merged)" not in err


def test_no_lookup_for_own_or_non_test(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    _slot(fake_host, 3, me, 1.5)
    _slot(
        fake_host,
        4,
        other,
        1.5,
        config_files=("/x/docker/docker-compose.debug.yaml",),
    )
    fake_host.prs["feat/x"] = MERGED
    assert _sweep(fake_host, me) == []
    assert fake_host.pr_calls == []
    assert fake_host.compose_calls == []


def test_no_lookup_for_main_or_detached(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me = make_worktree("me")
    for n, branch in ((3, "main"), (4, "master"), (5, None)):
        _slot(fake_host, n, make_worktree(f"wt{n}"), 1.5, WorktreeHead(branch, HEAD))
    fake_host.prs = {"main": MERGED, "master": MERGED, "feat/x": MERGED}
    assert _sweep(fake_host, me) == []
    assert fake_host.pr_calls == []
    assert fake_host.compose_calls == []


def test_lookup_positive_control(
    fake_host: FakeHost, make_worktree: MakeWt, capsys: pytest.CaptureFixture[str]
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    _slot(fake_host, 3, other, 1.5)
    fake_host.prs["feat/x"] = MERGED
    out = _sweep(fake_host, me)
    assert fake_host.pr_calls == ["feat/x"]
    assert [(s.slot, s.reason) for s in out] == [(3, "PR merged")]
    assert fake_host.compose_calls == [DOWN_S3]
    assert "idle 1.5h > 1h (PR merged) (last activity:" in capsys.readouterr().err


@pytest.mark.parametrize("with_candidate", [True, False])
def test_heads_failure_disables_fast_path(
    with_candidate: bool,
    fake_host: FakeHost,
    make_worktree: MakeWt,
    capsys: pytest.CaptureFixture[str],
) -> None:
    me, old, done = make_worktree("me"), make_worktree("old"), make_worktree("done")
    _slot(fake_host, 3, old, 4.5)
    if with_candidate:
        _slot(fake_host, 4, done, 1.5)
    fake_host.prs["feat/x"] = MERGED
    fake_host.heads_error = "git broke"
    out = _sweep(fake_host, me)
    assert [s.slot for s in out] == [3]
    assert fake_host.pr_calls == []
    assert capsys.readouterr().err.count("fast path disabled: git broke") == 1


def test_idle_threshold_text(monkeypatch: pytest.MonkeyPatch) -> None:
    assert (
        slots.idle_threshold_text() == "4h (1h for merged/closed or removed worktrees)"
    )
    monkeypatch.setenv("DF_SLOT_DONE_STALE_HOURS", "0.5")
    assert slots.idle_threshold_text().startswith("4h (0.5h for ")
    monkeypatch.setenv("DF_SLOT_STALE_HOURS", "0.25")
    assert slots.idle_threshold_text() == "0.25h"


DOWN_S4 = ["docker", "compose", "-p", "df-s4", "down", "-v", "--remove-orphans"]


def _busy_except(h: FakeHost, make_worktree: MakeWt, free: int) -> None:
    for n in range(slots.SLOT_COUNT):
        if n != free:
            reserve(_reg(h), n, make_worktree(f"busy{n}"), "t", int(NOW))


def _down_clears_stack(h: FakeHost, monkeypatch: pytest.MonkeyPatch) -> None:
    real = h.run

    def run(argv: list[str], env: dict[str, str], capture: bool) -> tuple[int, str]:
        out = real(argv, env, capture)
        if argv[:2] == ["docker", "compose"] and "down" in argv:
            h.projects.pop(argv[argv.index("-p") + 1], None)
        return out

    monkeypatch.setattr(h, "run", run)


def _ensure(h: FakeHost, root: Path, requested: int | None = None) -> int:
    return slots.ensure_slot(root, h, requested=requested).slot  # type: ignore[arg-type]


def test_ensure_with_free_slot_makes_no_lookup(
    fake_host: FakeHost, make_worktree: MakeWt
) -> None:
    me = make_worktree("me")
    fake_host.prs["feat/x"] = MERGED
    assert _ensure(fake_host, me) == 0
    assert fake_host.pr_calls == []


def test_ensure_reaps_removed_worktree_slot_without_lookup(
    fake_host: FakeHost,
    make_worktree: MakeWt,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    me = make_worktree("me")
    _busy_except(fake_host, make_worktree, 4)
    gone = tmp_path / "gone"
    reserve(_reg(fake_host), 4, gone, "t", int(NOW - 1.5 * H))
    fake_host.projects["df-s4"] = [owner(project="df-s4", wd=gone)]
    fake_host.container_active["df-s4"] = NOW - 1.5 * H
    _down_clears_stack(fake_host, monkeypatch)
    assert _ensure(fake_host, me) == 4
    assert fake_host.pr_calls == []
    assert DOWN_S4 in fake_host.compose_calls
    err = capsys.readouterr().err
    assert "auto-reaped slot 4 (df-s4)" in err
    assert "> 1h (worktree removed)" in err


def test_ensure_exhausted_runs_prepass_then_retries(
    fake_host: FakeHost, make_worktree: MakeWt, monkeypatch: pytest.MonkeyPatch
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    _busy_except(fake_host, make_worktree, 5)
    _slot(fake_host, 5, other, 1.5)
    fake_host.prs["feat/x"] = MERGED
    fake_host.on_pr_lookup = lambda b: _assert_unlocked(fake_host)
    _down_clears_stack(fake_host, monkeypatch)
    assert _ensure(fake_host, me) == 5
    assert fake_host.pr_calls == ["feat/x"]
    assert ["docker", "compose", "-p", "df-s5", "down", "-v", "--remove-orphans"] in (
        fake_host.compose_calls
    )


@pytest.mark.parametrize(
    ("requested", "head"), [(None, "no free test slot:"), (5, "slot 5 is not free:")]
)
def test_ensure_exhausted_after_retry_keeps_original_message(
    requested: int | None,
    head: str,
    fake_host: FakeHost,
    make_worktree: MakeWt,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    me, other = make_worktree("me"), make_worktree("other")
    _busy_except(fake_host, make_worktree, 5)
    _slot(fake_host, 5, other, 1.5)
    fake_host.prs["feat/x"] = PrLookup((PrInfo("open", HEAD),), None)
    with pytest.raises(SlotError) as exc:
        _ensure(fake_host, me, requested)
    assert type(exc.value) is SlotError
    assert str(exc.value).startswith(head)
    assert fake_host.pr_calls == ["feat/x"]
    assert (_reg(fake_host) / "slot-5").exists()
