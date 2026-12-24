# ruff: noqa: E501
"""T9 .github/workflows/package.yml, checked as text (no yaml dependency): triggers, runner, cost, merge-is-not-release."""
from __future__ import annotations

import re

from tests.package.helpers import ROOT, WORKFLOW

MAX_TIMEOUT_MIN = 25


def _text() -> str:
    assert WORKFLOW.is_file(), ".github/workflows/package.yml is missing"
    return WORKFLOW.read_text(encoding="utf-8")


def _on_block(text: str) -> str:
    m = re.search(r"^on:\s*\n((?:[ \t]+.*\n|\n)+)", text, re.M)
    assert m, "no top-level on: block"
    return m.group(1)


def test_t9_the_workflow_runs_only_by_hand_or_on_a_tag() -> None:
    """Cost: no pull_request, no branch push, no schedule. Tags and workflow_dispatch only (T9 task: owns package.yml)."""
    on = _on_block(_text())
    assert "workflow_dispatch" in on and "tags:" in on
    for forbidden in ("pull_request", "schedule", "branches:", "workflow_run"):
        assert forbidden not in on, forbidden


def test_t9_the_workflow_builds_on_the_pinned_windows_2025_with_a_timeout_and_no_matrix() -> None:
    t = _text()
    assert "runs-on: windows-2025" in t and "windows-latest" not in t
    assert "matrix" not in t
    m = re.findall(r"timeout-minutes:\s*(\d+)", t)
    assert m and all(int(x) <= MAX_TIMEOUT_MIN for x in m)
    assert "cancel-in-progress" in t  # same hygiene as ci.yml


def test_t9_the_workflow_installs_the_package_extra_and_builds_from_the_spec() -> None:
    t = _text()
    assert re.search(r"pip install .*\.\[[^\]]*gui[^\]]*package[^\]]*\]|pip install .*\.\[[^\]]*package[^\]]*gui[^\]]*\]", t)
    assert re.search(r"(pyinstaller|PyInstaller)\b.*packaging[/\\]fra\.spec", t)


def test_t9_the_workflow_runs_the_exe_smoke_and_records_the_sha256() -> None:
    t = _text()
    assert re.search(r"packaging[/\\]smoke_exe\.py", t)
    assert re.search(r"dist[/\\]fra\.exe", t)
    assert "sha256" in t.lower()


def test_t9_the_workflow_uploads_the_exe_as_an_artifact_only_and_makes_no_release() -> None:
    """Merge is not release: no release step, no tag creation, no write permission, no secrets."""
    t = _text()
    assert re.search(r"permissions:\s*\n\s+contents:\s*read", t)
    assert "contents: write" not in t
    for forbidden in ("gh release", "action-gh-release", "create-release", "git tag", "git push", "secrets.", "upload-release-asset"):
        assert forbidden not in t, forbidden
    assert "actions/upload-artifact" in t


def test_t9_the_ordinary_ci_workflow_is_untouched_by_packaging() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "pyinstaller" not in ci.lower() and "packaging" not in ci
