"""PRs into the survey review stack run the core PR checks, and nothing else widens.

Layer PRs target feature/surveys-integration or the previous layer branch.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
STACK = "feature/surveys-*"
PR_BASES: dict[str, list[str]] = {
    "unit-tests.yml": ["main", "fix/**", STACK],
    "playwright.yml": ["main", "fix/**", STACK],
    "frontend-format.yml": ["main", STACK],
    "frontend-shadcn-lint.yml": ["main", STACK],
    "shellcheck.yml": ["main", "fix/**", STACK],
}
STACK_BASES = [
    "feature/surveys-integration",
    "feature/surveys-01-stack-ci",
    "feature/surveys-13-e2e-docs",
]
OTHER_BASES = ["feature/other", "feature/surveys", "feature/surveys-01/nested", "fix-1"]


def _triggers(name: str) -> dict[str, Any]:
    workflow = yaml.safe_load((WORKFLOWS / name).read_text())
    # PyYAML reads the bare `on` key as boolean True.
    return workflow[True]


def _matches(pattern: str, ref: str) -> bool:
    """GitHub branch-filter glob: `*` stops at `/`, `**` does not."""
    regex = re.escape(pattern).replace(r"\*\*", "\0").replace(r"\*", "[^/]*")
    return re.fullmatch(regex.replace("\0", ".*"), ref) is not None


def _runs_for(name: str, base: str) -> bool:
    return any(_matches(p, base) for p in _triggers(name)["pull_request"]["branches"])


@pytest.mark.parametrize("name", PR_BASES)
def test_pr_bases_add_only_the_stack(name: str) -> None:
    assert _triggers(name)["pull_request"]["branches"] == PR_BASES[name]


@pytest.mark.parametrize("name", PR_BASES)
@pytest.mark.parametrize("base", STACK_BASES)
def test_stack_prs_run_core_checks(name: str, base: str) -> None:
    assert _runs_for(name, base)


@pytest.mark.parametrize("name", PR_BASES)
@pytest.mark.parametrize("base", OTHER_BASES)
def test_other_feature_bases_stay_excluded(name: str, base: str) -> None:
    assert not _runs_for(name, base)


@pytest.mark.parametrize("name", PR_BASES)
def test_push_triggers_stay_main_only(name: str) -> None:
    push = _triggers(name).get("push")
    assert push is None or push["branches"] == ["main"]


def test_stack_filter_appears_only_in_pr_check_workflows() -> None:
    widened = {
        p.name for p in WORKFLOWS.glob("*.yml") if "feature/surveys" in p.read_text()
    }
    assert widened == set(PR_BASES)


def test_runs_on_guard_sees_every_playwright_pr_base() -> None:
    playwright = set(_triggers("playwright.yml")["pull_request"]["branches"])
    assert playwright <= set(_triggers("shellcheck.yml")["pull_request"]["branches"])
