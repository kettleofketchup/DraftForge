from pathlib import Path

import pytest

from scripts import slots
from scripts.slot_tests._helpers import FakeHost, owner
from scripts.slots import FastPathInfo, PrInfo, PrLookup, Reservation, WorktreeHead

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
