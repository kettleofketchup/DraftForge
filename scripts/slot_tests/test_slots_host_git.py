import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from scripts import slots
from scripts.slot_tests._helpers import FakeHost
from scripts.slots import (
    PrInfo,
    PrLookup,
    SlotError,
    WorktreeHead,
    parse_pr_list,
    parse_worktree_porcelain,
)


def _porcelain(a: Path, b: Path, c: Path) -> str:
    return (
        f"worktree {a}\nHEAD aaa\nbranch refs/heads/feat/x\n\n"
        f"worktree {b}\nHEAD bbb\ndetached\n\n"
        f"worktree {c}\nbare\n"
    )


def test_porcelain_parses_branch_head_detached_and_bare(tmp_path: Path) -> None:
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    heads = parse_worktree_porcelain(_porcelain(a, b, c))
    assert heads == {
        a.resolve(): WorktreeHead("feat/x", "aaa"),
        b.resolve(): WorktreeHead(None, "bbb"),
        c.resolve(): WorktreeHead(None, None),
    }


def test_porcelain_keys_are_resolved(tmp_path: Path) -> None:
    target = tmp_path / "real"
    target.mkdir()
    link = tmp_path / "link"
    link.symlink_to(target)
    heads = parse_worktree_porcelain(
        f"worktree {link}\nHEAD abc\nbranch refs/heads/b\n"
    )
    assert list(heads) == [target.resolve()]
    assert heads[target.resolve()] == WorktreeHead("b", "abc")


def test_live_worktrees_is_heads_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    monkeypatch.setattr(slots, "_git", lambda root, *args: _porcelain(a, b, c))
    assert slots._live_worktrees(tmp_path) == set(slots._worktree_heads(tmp_path))
    assert slots._live_worktrees(tmp_path) == {a.resolve(), b.resolve(), c.resolve()}


def _pr(state: str, oid: str = "o1", cross: bool = False) -> dict[str, Any]:
    return {"number": 1, "state": state, "isCrossRepository": cross, "headRefOid": oid}


@pytest.mark.parametrize(
    ("stdout", "code", "expected"),
    [
        (json.dumps([_pr("MERGED")]), 0, PrLookup((PrInfo("merged", "o1"),), None)),
        (json.dumps([_pr("CLOSED")]), 0, PrLookup((PrInfo("closed", "o1"),), None)),
        (json.dumps([_pr("OPEN")]), 0, PrLookup((PrInfo("open", "o1"),), None)),
        (
            json.dumps([_pr("MERGED", "o1"), _pr("OPEN", "o2", cross=True)]),
            0,
            PrLookup((PrInfo("merged", "o1"),), None),
        ),
        ("[]", 0, PrLookup((), None)),
        ("{", 0, PrLookup((), "bad JSON")),
        ('{"a":1}', 0, PrLookup((), "unexpected gh output")),
        (json.dumps([{"state": "OPEN"}]), 0, PrLookup((), "unexpected gh output")),
        (
            json.dumps([{**_pr("OPEN"), "isCrossRepository": "no"}]),
            0,
            PrLookup((), "unexpected gh output"),
        ),
        (json.dumps([_pr("DRAFT")]), 0, PrLookup((), "unexpected PR state DRAFT")),
    ],
)
def test_pr_list_reducer(stdout: str, code: int, expected: PrLookup) -> None:
    assert parse_pr_list(code, stdout) == expected


def test_pr_list_nonzero_exit() -> None:
    r = parse_pr_list(4, "")
    assert r.prs == () and r.error is not None and r.error.startswith("exit 4")
    assert parse_pr_list(4, "", "") == PrLookup((), "exit 4")
    assert parse_pr_list(1, "out line\n", "\n  boom  \nmore") == PrLookup(
        (), "exit 1: boom"
    )
    assert parse_pr_list(1, "\nout line\n") == PrLookup((), "exit 1: out line")


def test_pr_lookup_never_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(*a: Any, **k: Any) -> Any:
        raise FileNotFoundError("gh")

    monkeypatch.setattr(slots.subprocess, "run", missing)
    assert slots._pr_lookup(tmp_path, "b", 10.0) == PrLookup((), "gh not found")

    def slow(*a: Any, **k: Any) -> Any:
        raise subprocess.TimeoutExpired(cmd="gh", timeout=10.0)

    monkeypatch.setattr(slots.subprocess, "run", slow)
    assert slots._pr_lookup(tmp_path, "b", 10.0) == PrLookup((), "timed out after 10s")

    seen: dict[str, Any] = {}

    def record(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        seen["argv"], seen["kw"] = argv, kw
        return subprocess.CompletedProcess(argv, 0, json.dumps([_pr("MERGED")]), "")

    monkeypatch.setattr(slots.subprocess, "run", record)
    r = slots._pr_lookup(tmp_path, "--repo=evil/x", 7.5)
    assert r == PrLookup((PrInfo("merged", "o1"),), None)
    assert seen["argv"][0] == "gh"
    assert "--head=--repo=evil/x" in seen["argv"]
    assert "--repo=evil/x" not in seen["argv"]
    assert seen["kw"]["cwd"] == tmp_path
    assert seen["kw"]["timeout"] == 7.5
    assert seen["kw"]["check"] is False


@pytest.mark.parametrize(("code", "expected"), [(0, True), (1, False), (128, None)])
def test_is_ancestor_maps_exit_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int, expected: bool | None
) -> None:
    seen: list[list[str]] = []

    def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        seen.append(argv)
        return subprocess.CompletedProcess(argv, code, "", "")

    monkeypatch.setattr(slots.subprocess, "run", run)
    assert slots._is_ancestor(tmp_path, "a1", "b2") is expected
    assert seen == [
        ["git", "-C", str(tmp_path), "merge-base", "--is-ancestor", "a1", "b2"]
    ]


def test_engine_id(monkeypatch: pytest.MonkeyPatch) -> None:
    def docker(out: tuple[int, str]) -> Any:
        return lambda args: subprocess.CompletedProcess(args, out[0], out[1], "err")

    seen: list[list[str]] = []

    def record(args: list[str]) -> Any:
        seen.append(args)
        return subprocess.CompletedProcess(args, 0, "host|/var/lib/docker\n", "")

    monkeypatch.setattr(slots, "_docker", record)
    assert slots._engine_id() == "host|/var/lib/docker"
    assert seen == [["info", "--format", "{{.Name}}|{{.DockerRootDir}}"]]
    for bad in ((1, ""), (0, "  ")):
        monkeypatch.setattr(slots, "_docker", docker(bad))
        with pytest.raises(SlotError, match="docker info failed"):
            slots._engine_id()


def test_fake_live_and_heads_agree(tmp_path: Path) -> None:
    only_heads, only_wt = tmp_path / "h", tmp_path / "w"
    h = FakeHost(tmp_path / "common", {only_wt})
    h.heads[only_heads] = WorktreeHead("b", "abc")
    assert h.live_worktrees(tmp_path) == {only_heads, only_wt}
    heads = h.worktree_heads(tmp_path)
    assert set(heads) == h.live_worktrees(tmp_path)
    assert heads[only_wt] == WorktreeHead(None, None)
    h.heads_error = "git broke"
    with pytest.raises(SlotError, match="git broke"):
        h.live_worktrees(tmp_path)
    with pytest.raises(SlotError, match="git broke"):
        h.worktree_heads(tmp_path)


def test_fake_pr_lookup_records_calls(tmp_path: Path) -> None:
    h = FakeHost(tmp_path / "common")
    seen: list[str] = []
    h.on_pr_lookup = seen.append
    h.prs["b"] = PrLookup((PrInfo("merged", "x"),), None)
    assert h.pr_lookup(tmp_path, "b", 10.0) == PrLookup((PrInfo("merged", "x"),), None)
    assert h.pr_lookup(tmp_path, "c", 5.0) == PrLookup((), "no fake PR")
    assert h.pr_calls == ["b", "c"] and seen == ["b", "c"]
    assert h.pr_timeouts == [("b", 10.0), ("c", 5.0)]
    h.engine = None
    with pytest.raises(SlotError, match="fake engine down"):
        h.engine_id()
