# ruff: noqa: E501
"""T9 build check testable on CI without building: spec, entry script, smoke settings, README (FRA-DEPLOY-02/04)."""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from fra.app import run
from fra.settings import load
from fra.sweep import sweep_frequencies
from tests.e2e.helpers import sim_factory_for
from tests.package.helpers import ENTRY, MAX_SMOKE_POINTS, PKG, ROOT, SMOKE_SETTINGS, SPEC


def _spec_calls() -> dict[str, ast.Call]:
    tree = ast.parse(SPEC.read_text(encoding="utf-8"))
    calls: dict[str, ast.Call] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            calls[node.func.id] = node
    return calls


def _kw(call: ast.Call, name: str) -> Any:
    for k in call.keywords:
        if k.arg == name:
            return k.value
    return None


def _strings(node: ast.AST | None) -> list[str]:
    return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)] if node else []


def test_t9_a_pyinstaller_spec_exists_and_parses() -> None:
    assert SPEC.is_file(), "packaging/fra.spec is missing"
    assert {"Analysis", "PYZ", "EXE"} <= set(_spec_calls())


def test_t9_the_spec_builds_one_file_not_a_folder() -> None:
    """FRA-DEPLOY-02: single portable exe. One-file form: EXE gets scripts, binaries and datas; no COLLECT."""
    calls = _spec_calls()
    assert "COLLECT" not in calls
    exe = calls["EXE"]
    text = " ".join(ast.unparse(a) for a in exe.args)
    assert "a.scripts" in text and "a.binaries" in text and "a.datas" in text
    excl = _kw(exe, "exclude_binaries")
    assert excl is None or (isinstance(excl, ast.Constant) and excl.value is False)


def test_t9_the_exe_is_named_fra_and_keeps_a_console_for_the_cli_json() -> None:
    """FRA-CLI-04 (one JSON object on stdout) needs a console exe on Windows. PROVISIONAL (owner may choose later)."""
    exe = _spec_calls()["EXE"]
    assert "fra" in _strings(_kw(exe, "name"))
    console = _kw(exe, "console")
    assert isinstance(console, ast.Constant) and console.value is True


def test_t9_the_spec_starts_from_the_one_entry_script() -> None:
    analysis = _spec_calls()["Analysis"]
    scripts = _strings(analysis.args[0] if analysis.args else _kw(analysis, "scripts"))
    assert any(s.replace("\\", "/").endswith("fra_entry.py") for s in scripts), scripts


def test_t9_the_spec_bundles_the_gui_toolkit_and_leaves_the_bench_tool_out() -> None:
    """GUI and CLI in one exe: Qt and the plot library are collected; fra_bench is a separate tool (T9 task text)."""
    analysis = _spec_calls()["Analysis"]
    text = SPEC.read_text(encoding="utf-8")
    assert "PySide6" in text and "pyqtgraph" in text
    hidden = _strings(_kw(analysis, "hiddenimports"))
    assert not any(h.startswith("fra_bench") for h in hidden)
    for key in ("scripts", "datas", "binaries"):
        assert not any("fra_bench" in s for s in _strings(_kw(analysis, key)))
    excludes = _strings(_kw(analysis, "excludes"))
    assert any(e.startswith("fra_bench") for e in excludes), "exclude fra_bench explicitly"


def test_t9_the_entry_script_dispatches_through_fra_app_run_and_imports_no_gui_toolkit_at_top_level() -> None:
    assert ENTRY.is_file(), "packaging/fra_entry.py is missing"
    tree = ast.parse(ENTRY.read_text(encoding="utf-8"))
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = [a.name for n in top for a in n.names] + [n.module or "" for n in top if isinstance(n, ast.ImportFrom)]
    assert any(n.startswith("fra") for n in names)
    assert not any(n.split(".")[0] in {"PySide6", "PyQt5", "PyQt6", "pyqtgraph"} for n in names)
    src = ENTRY.read_text(encoding="utf-8")
    assert "__main__" in src and "sys.argv[1:]" in src and "run" in src


def test_t9_the_entry_script_runs_the_cli_subcommand_like_python_m_fra(tmp_path: Path) -> None:
    """The exe entry is the frozen twin of ``python -m fra`` (FRA-CLI-09): same exit code, one JSON object."""
    assert ENTRY.is_file(), "packaging/fra_entry.py is missing"
    from fra.cli import PROVISIONAL_SPEC as spec
    from fra.contracts import CliCommand, CliExitCode

    env = {**os.environ, "XDG_CONFIG_HOME": str(tmp_path), "APPDATA": str(tmp_path)}
    cp = subprocess.run([sys.executable, str(ENTRY), "--sim", spec.subcommand, spec.commands[CliCommand.status]],
                        capture_output=True, text=True, timeout=60, env=env, cwd=tmp_path)
    assert cp.returncode == spec.exit_codes[CliExitCode.success], cp.stderr
    assert json.loads(cp.stdout)["command"] == CliCommand.status.value


def test_t9_the_smoke_settings_file_is_a_short_loopback_sweep_that_loads() -> None:
    assert SMOKE_SETTINGS.is_file(), "packaging/smoke_settings.json is missing"
    s = load(SMOKE_SETTINGS)
    assert s.host in {"127.0.0.1", "localhost", "::1"}
    assert s.autoScale is True and s.startFrequency and s.stopFrequency and s.pointsPerDecade
    n = len(sweep_frequencies(s.startFrequency, s.stopFrequency, s.pointsPerDecade))
    assert 2 <= n <= MAX_SMOKE_POINTS, n


def test_t9_the_smoke_settings_really_run_a_valid_sweep_on_the_sim_through_the_cli(tmp_path: Path) -> None:
    """Not a paper file: the sweep starts (no refusal for an unset limit) and every point is valid."""
    import io

    from fra.cli import PROVISIONAL_SPEC as spec
    from fra.contracts import CliCommand, CliExitCode

    s = load(SMOKE_SETTINGS)
    n = len(sweep_frequencies(s.startFrequency, s.stopFrequency, s.pointsPerDecade))  # type: ignore[arg-type]
    out = io.StringIO()
    rc = run(["--sim", spec.subcommand, spec.commands[CliCommand.sweep], spec.options["settingsFile"], str(SMOKE_SETTINGS)],
             stdout=out, stderr=io.StringIO(), sim_factory=sim_factory_for([]))
    doc = json.loads(out.getvalue())
    assert rc == doc["exitCode"] == spec.exit_codes[CliExitCode.success], out.getvalue()
    assert doc["ok"] is True and doc["pointCount"] == n


def test_t9_the_exe_smoke_selftest_works_from_the_settings_file_in_the_config_dir(tmp_path: Path) -> None:
    """The exe has no rig: ``--sim --selftest`` reads settings.json from the config dir (APPDATA / XDG_CONFIG_HOME).
    With the smoke settings there it must exit 0; without them (defaults, limits unset) the sweep is refused (1)."""
    assert SMOKE_SETTINGS.is_file(), "packaging/smoke_settings.json is missing"
    cfg = tmp_path / "cfg"
    (cfg / "fra").mkdir(parents=True)
    (cfg / "fra" / "settings.json").write_text(SMOKE_SETTINGS.read_text(encoding="utf-8"), encoding="utf-8")
    env = {**os.environ, "XDG_CONFIG_HOME": str(cfg), "APPDATA": str(cfg)}
    ok = subprocess.run([sys.executable, "-m", "fra", "--sim", "--selftest"], capture_output=True, text=True,
                        timeout=120, env=env, cwd=tmp_path)
    assert ok.returncode == 0, ok.stderr
    empty = tmp_path / "empty"
    env2 = {**os.environ, "XDG_CONFIG_HOME": str(empty), "APPDATA": str(empty)}
    bad = subprocess.run([sys.executable, "-m", "fra", "--sim", "--selftest"], capture_output=True, text=True,
                         timeout=120, env=env2, cwd=tmp_path)
    assert bad.returncode == 1


def test_t9_the_readme_has_a_packaging_section_with_the_build_command_and_the_manual_windows_11_check() -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    low = text.lower()
    assert "packaging" in low and "packaging/fra.spec" in text and "pyinstaller" in low
    assert "single exe" in low or "one exe" in low
    assert "windows 11" in low and "smoke" in low


def test_t9_pyproject_has_the_package_extra_with_pyinstaller() -> None:
    import tomllib

    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert any(d.lower().startswith("pyinstaller") for d in cfg["project"]["optional-dependencies"]["package"])
    assert PKG.is_dir(), "packaging/ is missing"
