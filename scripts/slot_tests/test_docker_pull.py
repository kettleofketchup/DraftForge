"""docker::test-pull pulls only the images the test stack runs."""

import re
import subprocess
from pathlib import Path

import pytest

from scripts.slot_tests._docker_stub import JUST, ROOT, calls, docker_stub, run_just

REGISTRY = "ghcr.io/kettleofketchup/draftforge"

pytestmark = pytest.mark.skipif(JUST is None, reason="just is not on PATH")


def content_hash(service: str) -> str:
    return subprocess.run(
        [str(ROOT / "scripts/hash-docker-image.sh"), service],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def test_test_pull_pulls_only_the_stack_images(tmp_path: Path) -> None:
    stack = {
        f"{REGISTRY}/backend-dev:{content_hash('backend')}",
        f"{REGISTRY}/frontend-dev:{content_hash('frontend')}",
        f"{REGISTRY}/nginx:{content_hash('nginx')}",
    }
    env, log = docker_stub(tmp_path, existing=stack)
    env.pop("DF_PW_CONTAINER", None)
    result = run_just(env, "docker::test-pull")
    assert result.returncode == 0, result.stdout + result.stderr
    pulled = {argv[-1] for argv in calls(log) if argv[:1] == ["pull"]}
    assert pulled == stack
    assert not [
        ref for ref in pulled if re.search(r"/draftforge/(backend|frontend):", ref)
    ]


def test_test_pull_adds_the_playwright_runner_in_container_mode(tmp_path: Path) -> None:
    stack = {
        f"{REGISTRY}/backend-dev:{content_hash('backend')}",
        f"{REGISTRY}/frontend-dev:{content_hash('frontend')}",
        f"{REGISTRY}/nginx:{content_hash('nginx')}",
        f"{REGISTRY}/playwright-runner:{content_hash('playwright')}",
    }
    env, log = docker_stub(tmp_path, existing=stack)
    env["DF_PW_CONTAINER"] = "1"
    result = run_just(env, "docker::test-pull")
    assert result.returncode == 0, result.stdout + result.stderr
    pulled = {argv[-1] for argv in calls(log) if argv[:1] == ["pull"]}
    assert pulled == stack


def test_keep_latest_pulls_by_hash_without_moving_latest(tmp_path: Path) -> None:
    ref = f"{REGISTRY}/backend-dev:{content_hash('backend')}"
    env, log = docker_stub(tmp_path, existing={ref})
    env["DF_PULL_KEEP_LATEST"] = "1"
    result = run_just(env, "docker::pull-image", "backend", "backend-dev")
    assert result.returncode == 0, result.stdout + result.stderr
    recorded = calls(log)
    assert ["pull", "-q", ref] in recorded
    assert not [argv for argv in recorded if argv[:1] == ["tag"]]


def test_keep_latest_never_falls_back_to_pulling_latest(tmp_path: Path) -> None:
    env, log = docker_stub(tmp_path, existing={f"{REGISTRY}/backend-dev:latest"})
    env["DF_PULL_KEEP_LATEST"] = "1"
    result = run_just(env, "docker::pull-image", "backend", "backend-dev")
    assert result.returncode == 1
    assert not [
        a for a in calls(log) if a[:1] == ["pull"] and a[-1].endswith(":latest")
    ]


def test_ensure_stack_images_pulls_only_missing_hashes_and_keeps_latest(
    tmp_path: Path,
) -> None:
    nginx = f"{REGISTRY}/nginx:{content_hash('nginx')}"
    env, log = docker_stub(tmp_path, existing={nginx})
    for k in ("DF_PW_CONTAINER", "DF_BACKEND_DEV_TAG", "DF_FRONTEND_DEV_TAG"):
        env.pop(k, None)
    env["DF_NGINX_TAG"] = ""
    result = run_just(env, "docker::ensure-stack-images")
    assert result.returncode == 0, result.stdout + result.stderr
    pulled = {argv[-1] for argv in calls(log) if argv[:1] == ["pull"]}
    assert pulled == {
        f"{REGISTRY}/backend-dev:{content_hash('backend')}",
        f"{REGISTRY}/frontend-dev:{content_hash('frontend')}",
    }
    assert "those services run :latest" in result.stderr


def test_ensure_stack_images_warns_without_a_python(tmp_path: Path) -> None:
    env, log = docker_stub(tmp_path)
    env["DF_JUST_PYTHON"] = str(tmp_path / "no-venv/bin/python")
    result = run_just(env, "docker::ensure-stack-images")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "could not check this checkout's stack images" in result.stderr
    assert not [argv for argv in calls(log) if argv[:1] == ["pull"]]
