# ruff: noqa: E501
"""API contract of part T9 (packaging: one PyInstaller one-file exe holding the GUI and the CLI), written red first.

Desk wording (sysml-models/models/FraModel.sysml):
  FRA-DEPLOY-01 "The PC software shall run on Windows."  (VerifyRunsOnWindows, demo: start it and run a sweep)
  FRA-DEPLOY-02 "The PC software shall be delivered as a single portable, self-contained exe file that holds both
                 the GUI and the command-line interface."  (VerifyWindowsInstaller, demo, clean Windows 11 PC)
  FRA-DEPLOY-04 "The PC software shall run on a target PC without a separate Python or other language-runtime
                 install."  (VerifyNoRuntimeInstall, test)
  FRA-CLI-09 packaged proof: VerifyCliInSingleExe "the exe starts the CLI by its subcommand or flag and runs
                 identify, with nothing else installed."

FILES THE PERFORMER MUST CREATE (no change under src/fra is needed for these; README gets a Packaging section)
================================================================================================================
packaging/fra_entry.py     entry script of the exe: ``from fra.app import run`` and, under ``if __name__ == "__main__"``,
                           ``sys.exit(run(sys.argv[1:]))``. A frozen exe has no ``python -m``. It imports no GUI toolkit at
                           module level (the CLI path stays Qt free).
packaging/fra.spec         PyInstaller spec, ONE FILE: Analysis([... 'fra_entry.py'], hiddenimports covering PySide6 and
                           pyqtgraph, excludes fra_bench) -> PYZ -> EXE(pyz, a.scripts, a.binaries, a.datas, name='fra',
                           console=True). No COLLECT, no exclude_binaries. console=True because the CLI writes its one JSON
                           object to stdout (FRA-CLI-04) and a windowed exe has no stdout on Windows; the console window
                           beside the GUI is the accepted price (PROVISIONAL, owner may choose two exes later; the desk says one).
packaging/smoke_settings.json   the settings file (JSON, PROVISIONAL format) of the smoke: a short RC sweep on the sim
                           (at most 12 points, autoScale on, host loopback, every limit and timeout set so a sweep starts).
packaging/smoke_exe.py     module + script ``python packaging/smoke_exe.py <exe>`` (see below).
.github/workflows/package.yml   workflow_dispatch and tag push only, windows-2025, builds and smokes the exe.
README.md                  a Packaging section.

``packaging/smoke_exe.py`` API (stdlib only; may import fra for the spec table)
------------------------------------------------------------------------------
``windows_system_dirs(env=None) -> list[str]``   SystemRoot\\System32, SystemRoot, SystemRoot\\System32\\Wbem (from env SystemRoot).
``scrubbed_env(base_env, system_dirs, config_dir) -> dict[str, str]``
    PATH = os.pathsep.join(system_dirs) only; PYTHONHOME, PYTHONPATH, PYTHONSTARTUP, PYTHONUSERBASE, VIRTUAL_ENV, CONDA_PREFIX
    removed; APPDATA and XDG_CONFIG_HOME = str(config_dir) (the exe reads settings.json there, fra.settings.default_path);
    SystemRoot, windir, TEMP, TMP, QT_QPA_PLATFORM kept when present in base_env.
``python_resolvable(env) -> bool``   True when python, python3, py (also .exe) is found on env["PATH"].
``StepResult`` (frozen dataclass: name, ok, returncode, detail)  and  ``SmokeReport`` (steps: list[StepResult], ``ok`` property).
``run_smoke(exe, *, system_dirs=None, timeout=300.0, base_env=None) -> SmokeReport``
    1. step "no-python": the scrubbed PATH resolves no python; if it does, the report is not ok and the exe is NOT started.
    2. step "selftest":  [exe, --sim, --selftest] returns 0 (T10 test switches, PROVISIONAL names).
    3. step "cli-identify": [exe, --sim, <cli subcommand>, <identify>, ...] returns the success code, stdout one JSON object
       with a non-empty "detail" (VerifyCliInSingleExe).
    4. step "cli-sweep": [exe, --sim, <cli>, <sweep>, --settings-file packaging/smoke_settings.json] returns the success code,
       stdout one JSON object with ok true and pointCount == the settings' point count.
    subcommand, command names, option flags and exit numbers are read from ``fra.cli.PROVISIONAL_SPEC`` by key, never typed.
    A step that fails or times out is recorded; later steps still run. The settings file is copied into config_dir/fra/settings.json.
``main(argv=None) -> int``   0 when the report is ok; prints the report as one JSON object on stdout, plus the exe sha256 line
                             on stderr (the owner check records Windows build, sha256 and result in the PR).
"""
from __future__ import annotations

import importlib.util
import os
import stat
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "packaging"
SPEC = PKG / "fra.spec"
ENTRY = PKG / "fra_entry.py"
SMOKE_SETTINGS = PKG / "smoke_settings.json"
SMOKE_PY = PKG / "smoke_exe.py"
WORKFLOW = ROOT / ".github" / "workflows" / "package.yml"
MAX_SMOKE_POINTS = 12


def load_smoke() -> ModuleType:
    """packaging/ is not a package: load smoke_exe.py by path (fails red while the file is missing)."""
    spec = importlib.util.spec_from_file_location("fra_packaging_smoke_exe", SMOKE_PY)
    assert spec is not None and spec.loader is not None and SMOKE_PY.is_file(), f"{SMOKE_PY} is missing"
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def standin_exe(directory: Path, name: str = "fra-standin", extra: str = "") -> Path:
    """A stand-in for the built exe on a Linux CI box: a shell script that runs ``python -m fra`` by absolute path."""
    path = directory / name
    path.write_text(f"#!/bin/sh\n{extra}exec '{sys.executable}' -m fra \"$@\"\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def posix_only() -> bool:
    return os.name == "posix"
