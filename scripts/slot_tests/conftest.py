import os
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts import stack_images  # noqa: E402
from scripts.slot_tests._helpers import (  # noqa: E402
    FakeHost,
    unexpected_backend_entries,
)

FAKE_HASH = "f" * 64
REAL_CONTENT_HASH = stack_images.content_hash
REAL_IMAGE_PRESENT = stack_images.image_present


@pytest.fixture(autouse=True)
def _scrub_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in list(os.environ):
        if k.startswith(("DF_", "COMPOSE_")) or k in (
            "CI",
            "GITHUB_ACTIONS",
            "RUNNER_TEMP",
            "GITHUB_WORKSPACE",
        ):
            monkeypatch.delenv(k)


@pytest.fixture(autouse=True)
def _local_stack_images(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep compose_env off the real engine: every stack image is local at FAKE_HASH."""
    monkeypatch.setattr(stack_images, "content_hash", lambda service, root: FAKE_HASH)
    monkeypatch.setattr(stack_images, "image_present", lambda ref: True)


@pytest.fixture(autouse=True)
def _systemd_user_dir(
    _scrub_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DF_SYSTEMD_USER_DIR", str(tmp_path / "systemd-user"))


@pytest.fixture(scope="session", autouse=True)
def _backend_untouched() -> Iterator[None]:
    backend = ROOT / "backend"
    before = {p.name for p in backend.iterdir()}
    yield
    added = unexpected_backend_entries(before, {p.name for p in backend.iterdir()})
    assert not added, f"slot tests created files in the real backend/: {sorted(added)}"


@pytest.fixture
def fake_host(tmp_path: Path) -> FakeHost:
    return FakeHost(tmp_path / "git-common")


@pytest.fixture
def make_worktree(tmp_path: Path, fake_host: FakeHost) -> Callable[[str], Path]:
    def make(name: str) -> Path:
        p = tmp_path / name
        (p / "docker").mkdir(parents=True)
        p = p.resolve()
        fake_host.worktrees.add(p)
        return p

    return make
