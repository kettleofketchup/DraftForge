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
