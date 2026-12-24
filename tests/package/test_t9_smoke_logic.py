# ruff: noqa: E501
"""T9 packaged smoke logic (packaging/smoke_exe.py), tested on Linux with a stand-in exe (a script around ``python -m fra``).

Desk: FRA-DEPLOY-04 VerifyNoRuntimeInstall ("clean Windows PC with no Python ... installed. Pass: the software starts and
runs a sweep"), VerifyCliInSingleExe ("the exe starts the CLI by its subcommand or flag and runs identify"). The T9 task
acceptance: the smoke runs the exe with PATH reduced to the Windows system directories, PYTHONHOME and PYTHONPATH unset, and
asserts python is not resolvable on that PATH first.
"""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from tests.package.helpers import SMOKE_SETTINGS, load_smoke, posix_only, standin_exe

pytestmark = pytest.mark.skipif(not posix_only(), reason="stand-in exe is a shell script")


def _names(report: object) -> list[str]:
    return [s.name for s in report.steps]  # type: ignore[attr-defined]


def test_t9_scrubbed_env_keeps_only_the_system_dirs_and_drops_every_python_variable(tmp_path: Path) -> None:
    smoke = load_smoke()
    base = {"PATH": "/opt/py/bin:/usr/bin", "PYTHONHOME": "/x", "PYTHONPATH": "/y", "PYTHONSTARTUP": "/s",
            "VIRTUAL_ENV": "/v", "CONDA_PREFIX": "/c", "SystemRoot": "C:\\Windows", "TEMP": "/t", "SECRET_THING": "no",
            "QT_QPA_PLATFORM": "offscreen"}
    env = smoke.scrubbed_env(base, ["/sys1", "/sys2"], tmp_path)
    assert env["PATH"] == os.pathsep.join(["/sys1", "/sys2"])
    for gone in ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "VIRTUAL_ENV", "CONDA_PREFIX", "SECRET_THING"):
        assert gone not in env
    assert env["APPDATA"] == str(tmp_path) and env["XDG_CONFIG_HOME"] == str(tmp_path)
    assert env["SystemRoot"] == "C:\\Windows" and env["TEMP"] == "/t" and env["QT_QPA_PLATFORM"] == "offscreen"


def test_t9_windows_system_dirs_come_from_systemroot() -> None:
    dirs = load_smoke().windows_system_dirs({"SystemRoot": "C:\\Windows"})
    low = [d.lower().replace("/", "\\") for d in dirs]
    # The SystemRoot folder itself is not on the PATH: the runner image keeps py.exe (the Python launcher) there, which
    # made the first real build fail its no-python step. The harness was wrong, not the desk.
    assert "c:\\windows\\system32" in low and "c:\\windows" not in low
    assert all(d.lower().startswith("c:\\windows") for d in dirs)


def test_t9_python_resolvable_sees_a_python_on_the_path_and_not_an_empty_one(tmp_path: Path) -> None:
    smoke = load_smoke()
    empty, withpy = tmp_path / "empty", tmp_path / "withpy"
    empty.mkdir()
    withpy.mkdir()
    py = withpy / "python3"
    py.write_text("#!/bin/sh\n", encoding="utf-8")
    py.chmod(py.stat().st_mode | stat.S_IXUSR)
    assert smoke.python_resolvable({"PATH": str(empty)}) is False
    assert smoke.python_resolvable({"PATH": str(withpy)}) is True


def test_t9_the_smoke_passes_all_four_steps_on_a_good_exe_and_prints_a_report(tmp_path: Path) -> None:
    smoke = load_smoke()
    exe = standin_exe(tmp_path)
    nodirs = tmp_path / "sysdir"
    nodirs.mkdir()
    report = smoke.run_smoke(exe, system_dirs=[str(nodirs)], timeout=120.0)
    assert [s.name for s in report.steps] == ["no-python", "selftest", "cli-identify", "cli-sweep"]
    assert report.ok, [(s.name, s.returncode, s.detail) for s in report.steps]


def test_t9_the_smoke_refuses_to_start_the_exe_when_python_is_resolvable(tmp_path: Path) -> None:
    smoke = load_smoke()
    marker = tmp_path / "started"
    exe = standin_exe(tmp_path, extra=f"touch '{marker}'\n")
    pydir = tmp_path / "pydir"
    pydir.mkdir()
    (pydir / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    (pydir / "python3").chmod(0o755)
    report = smoke.run_smoke(exe, system_dirs=[str(pydir)], timeout=30.0)
    assert not report.ok and report.steps[0].name == "no-python" and not report.steps[0].ok
    assert not marker.exists(), "the exe was started although python is resolvable"


def test_t9_the_smoke_fails_and_names_the_step_when_the_exe_fails(tmp_path: Path) -> None:
    smoke = load_smoke()
    bad = tmp_path / "bad-exe"
    bad.write_text("#!/bin/sh\nexit 7\n", encoding="utf-8")
    bad.chmod(0o755)
    nodirs = tmp_path / "sysdir"
    nodirs.mkdir()
    report = smoke.run_smoke(bad, system_dirs=[str(nodirs)], timeout=30.0)
    assert not report.ok
    failed = [s for s in report.steps if not s.ok]
    assert [s.name for s in failed] == ["selftest", "cli-identify", "cli-sweep"]  # later steps still run
    assert failed[0].returncode == 7


def test_t9_the_smoke_reads_names_and_codes_from_the_cli_spec_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Provisional names live in fra.cli.PROVISIONAL_SPEC only: a renamed subcommand must reach the smoke command line."""
    smoke = load_smoke()
    log = tmp_path / "argv.log"
    exe = tmp_path / "logger"
    exe.write_text(f"#!/bin/sh\necho \"$@\" >> '{log}'\nexit 0\n", encoding="utf-8")
    exe.chmod(0o755)
    nodirs = tmp_path / "sysdir"
    nodirs.mkdir()
    from fra import cli

    spec = cli.PROVISIONAL_SPEC
    smoke.run_smoke(exe, system_dirs=[str(nodirs)], timeout=30.0)
    lines = log.read_text().splitlines()
    assert any(spec.subcommand in ln.split() and spec.commands[next(iter(spec.commands))] in ln for ln in lines[1:])
    assert sum(spec.subcommand in ln.split() for ln in lines) == 2  # identify and sweep
    assert any("--sim" in ln and "--selftest" in ln for ln in lines)


def test_t9_main_returns_0_for_a_good_exe_and_prints_one_json_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    smoke = load_smoke()
    exe = standin_exe(tmp_path)
    nodirs = tmp_path / "sysdir"
    nodirs.mkdir()
    rc = smoke.main([str(exe), "--system-dir", str(nodirs)])
    out = capsys.readouterr()
    assert rc == 0 and json.loads(out.out)["ok"] is True
    assert "sha256" in out.err.lower()
    assert SMOKE_SETTINGS.is_file()


def test_t9_the_no_python_detail_names_the_file_found(tmp_path: Path) -> None:
    smoke = load_smoke()
    pydir = tmp_path / "pydir"
    pydir.mkdir()
    (pydir / "python3").write_text("#!/bin/sh\n", encoding="utf-8")
    (pydir / "python3").chmod(0o755)
    report = smoke.run_smoke(standin_exe(tmp_path), system_dirs=[str(pydir)], timeout=30.0)
    assert str(pydir / "python3") in report.steps[0].detail


def test_t9_scrubbed_env_keeps_systemroot_when_the_base_keys_are_upper_case(tmp_path: Path) -> None:
    """dict(os.environ) on Windows has upper-case keys; losing SystemRoot made Winsock fail (WinError 10106) in the exe."""
    smoke = load_smoke()
    env = smoke.scrubbed_env({"SYSTEMROOT": "C:\\Windows", "WINDIR": "C:\\Windows", "TEMP": "/t"}, ["/s"], tmp_path)
    assert env["SystemRoot"] == "C:\\Windows" and env["windir"] == "C:\\Windows" and env["TEMP"] == "/t"
    assert smoke.windows_system_dirs({"SYSTEMROOT": "D:\\W"})[0] == "D:\\W\\System32"
