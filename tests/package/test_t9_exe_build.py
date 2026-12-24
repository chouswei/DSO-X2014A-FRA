# ruff: noqa: E501
"""T9 the real exe build: slow, opt-in (``FRA_BUILD_EXE=1``), needs the ``package`` extra. NOT part of ordinary CI.

How CI runs it: only the packaging workflow (``.github/workflows/package.yml``, workflow_dispatch and tags) on windows-2025:
``FRA_BUILD_EXE=1 python -m pytest tests/package/test_t9_exe_build.py -m slow -q``. Cost: pip install of PySide6 and PyInstaller
(cached), one PyInstaller one-file build (about 3 to 8 minutes on the runner) and three exe starts (a few seconds each);
Windows minutes are billed at twice the Linux rate on private repos. Ordinary ci.yml (ubuntu and windows) shows these tests as
skipped lines in -rs and builds nothing.
The Windows 11 claim stays a manual smoke on a real PC (not this test).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.package.helpers import ROOT, SPEC, load_smoke

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(os.environ.get("FRA_BUILD_EXE") != "1", reason="opt-in: set FRA_BUILD_EXE=1 (slow, builds the exe)"),
]


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    pytest.importorskip("PyInstaller")
    assert SPEC.is_file(), "packaging/fra.spec is missing"
    out = tmp_path_factory.mktemp("exe")
    cp = subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", str(out / "dist"),
                         "--workpath", str(out / "work"), str(SPEC)], cwd=ROOT, capture_output=True, text=True, timeout=1500)
    assert cp.returncode == 0, cp.stderr[-2000:]
    return out / "dist"


def test_t9_the_build_makes_exactly_one_file_named_fra(built: Path) -> None:
    files = list(built.iterdir())
    assert [p.name for p in files] == ["fra.exe" if sys.platform == "win32" else "fra"], files  # no folder, no _internal
    assert files[0].is_file() and files[0].stat().st_size > 10_000_000  # Qt inside: a stub would be far smaller


def test_t9_the_built_exe_passes_the_scrubbed_smoke(built: Path) -> None:
    """FRA-DEPLOY-04 / FRA-CLI-09 packaged: selftest, identify and a sweep with python off the PATH."""
    smoke = load_smoke()
    exe = next(built.iterdir())
    dirs = None if sys.platform == "win32" else [str(built.parent / "empty")]  # a Linux box has python in /usr/bin
    if dirs:
        Path(dirs[0]).mkdir(exist_ok=True)
    report = smoke.run_smoke(exe, system_dirs=dirs, timeout=300.0)
    assert report.ok, [(s.name, s.returncode, s.detail) for s in report.steps]
