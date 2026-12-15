"""Each checkout's stacks run its own :<content-hash> images, not the shared :latest."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts import stack_images
from scripts.slot_tests._docker_stub import calls, docker_stub
from scripts.slot_tests._helpers import REG, ROOTX, FakeHost
from scripts.slot_tests.conftest import (
    FAKE_HASH,
    REAL_CONTENT_HASH,
    REAL_IMAGE_PRESENT,
)
from scripts.slots import compose_env, run_one_off, slot_env_for
from scripts.stack_images import REGISTRY

ROOT = Path(__file__).resolve().parents[2]
TAG_KEYS = ("DF_BACKEND_DEV_TAG", "DF_FRONTEND_DEV_TAG", "DF_NGINX_TAG")
STACK_FILES = (
    "docker-compose.test.yaml",
    "docker-compose.debug.yaml",
    "docker-compose.debug.m1.yaml",
)


def _local(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    """Only these images are present locally, each at FAKE_HASH."""
    refs = {f"{REGISTRY}/{n}:{FAKE_HASH}" for n in names}
    monkeypatch.setattr(stack_images, "image_present", lambda ref: ref in refs)


def test_local_hash_images_are_used() -> None:
    assert stack_images.resolve_tags(ROOT, {}) == dict.fromkeys(TAG_KEYS, FAKE_HASH)


def test_missing_hash_image_falls_back_to_latest_with_a_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _local(monkeypatch, "frontend-dev", "nginx")
    warnings: list[str] = []
    tags = stack_images.resolve_tags(ROOT, {}, warnings.append)
    assert tags == {
        "DF_BACKEND_DEV_TAG": "latest",
        "DF_FRONTEND_DEV_TAG": FAKE_HASH,
        "DF_NGINX_TAG": FAKE_HASH,
    }
    [warning] = warnings
    assert f"backend-dev:{FAKE_HASH[:12]}" in warning and "latest" in warning


def test_unhashable_checkout_falls_back_to_latest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(stack_images, "content_hash", lambda service, root: None)
    warnings: list[str] = []
    assert stack_images.resolve_tags(ROOT, {}, warnings.append) == dict.fromkeys(
        TAG_KEYS, "latest"
    )
    assert len(warnings) == 3


def test_caller_pinned_tag_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    _local(monkeypatch)
    warnings: list[str] = []
    tags = stack_images.resolve_tags(
        ROOT, {"DF_BACKEND_DEV_TAG": "pinned"}, warnings.append
    )
    assert tags["DF_BACKEND_DEV_TAG"] == "pinned"
    assert len(warnings) == 2


def test_missing_lists_pull_recipes_only_for_absent_unpinned_images(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _local(monkeypatch, "nginx")
    assert stack_images.missing_pulls(ROOT, {"DF_FRONTEND_DEV_TAG": "x"}) == [
        "docker::backend::pull-dev"
    ]
    assert stack_images.missing_pulls(ROOT, {"DF_PW_CONTAINER": "1"}) == [
        "docker::backend::pull-dev",
        "docker::frontend::pull-dev",
        "docker::frontend::pull-pw",
    ]


def test_env_lines_include_the_runner_image_only_in_container_mode() -> None:
    assert stack_images.env_lines(ROOT, {}) == [f"{k}={FAKE_HASH}" for k in TAG_KEYS]
    assert stack_images.env_lines(ROOT, {"DF_PW_CONTAINER": "1"})[-1] == (
        f"DF_PW_IMAGE={REGISTRY}/playwright-runner:{FAKE_HASH}"
    )


def test_pw_image_falls_back_to_latest(monkeypatch: pytest.MonkeyPatch) -> None:
    _local(monkeypatch)
    assert stack_images.resolve_pw_image(ROOT, {}, lambda m: None) == (
        f"{REGISTRY}/playwright-runner:latest"
    )


@pytest.mark.parametrize("stack", ["test", "dev", "dev-m1"])
def test_compose_env_carries_the_tags(stack: str) -> None:
    slot = slot_env_for(3, ROOTX, "t", REG) if stack == "test" else None
    env = compose_env(stack, slot)  # type: ignore[arg-type]
    assert {k: env[k] for k in TAG_KEYS} == dict.fromkeys(TAG_KEYS, FAKE_HASH)


@pytest.mark.parametrize("stack", ["prod", "release"])
def test_prod_stacks_get_no_dev_tags(stack: str) -> None:
    assert not set(TAG_KEYS) & set(compose_env(stack))  # type: ignore[arg-type]


def test_ephemeral_run_carries_the_tags(
    fake_host: FakeHost, make_worktree: object
) -> None:
    wt = make_worktree("a")  # type: ignore[operator]
    run_one_off(["--rm", "backend", "true"], root=wt, host=fake_host)
    run_env = next(e for e in fake_host.run_envs if "DF_BACKEND_DEV_TAG" in e)
    assert run_env["COMPOSE_PROJECT_NAME"].startswith("df-run-")
    assert {k: run_env[k] for k in TAG_KEYS} == dict.fromkeys(TAG_KEYS, FAKE_HASH)


@pytest.mark.parametrize("name", STACK_FILES)
def test_stack_files_read_the_tag_variables(name: str) -> None:
    text = (ROOT / "docker" / name).read_text()
    assert "draftforge/backend-dev:${DF_BACKEND_DEV_TAG:-latest}" in text
    assert "draftforge/frontend-dev:${DF_FRONTEND_DEV_TAG:-latest}" in text
    assert "draftforge/nginx:${DF_NGINX_TAG:-latest}" in text
    assert ":latest\n" not in text


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker compose missing")
def test_compose_config_renders_the_hash_tags(tmp_path: Path) -> None:
    env = {"PATH": "/usr/bin:/bin", **dict.fromkeys(TAG_KEYS, FAKE_HASH)}
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--project-directory",
            str(ROOT),
            "-f",
            str(ROOT / "docker/docker-compose.test.yaml"),
            "config",
            "--format",
            "json",
        ],
        env={**env, "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.skip(f"docker compose config unavailable: {result.stderr[:200]}")
    services = json.loads(result.stdout)["services"]
    assert services["backend"]["image"].endswith(f"/backend-dev:{FAKE_HASH}")
    assert services["frontend"]["image"].endswith(f"/frontend-dev:{FAKE_HASH}")
    assert services["nginx"]["image"].endswith(f"/nginx:{FAKE_HASH}")


def test_real_lookup_uses_this_checkouts_hash(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(stack_images, "content_hash", REAL_CONTENT_HASH)
    monkeypatch.setattr(stack_images, "image_present", REAL_IMAGE_PRESENT)
    real = subprocess.run(
        [str(ROOT / "scripts/hash-docker-image.sh"), "backend", str(ROOT)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    env, log = docker_stub(tmp_path, existing=[f"{REGISTRY}/backend-dev:{real}"])
    monkeypatch.setenv("PATH", env["PATH"])
    tags = stack_images.resolve_tags(ROOT, {}, lambda m: None)
    assert tags["DF_BACKEND_DEV_TAG"] == real
    assert tags["DF_NGINX_TAG"] == "latest"
    inspected = [c[-1] for c in calls(log) if c[:2] == ["image", "inspect"]]
    assert f"{REGISTRY}/backend-dev:{real}" in inspected
