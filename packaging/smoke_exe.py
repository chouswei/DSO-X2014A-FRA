"""Smoke run of the built single exe (FRA-DEPLOY-04, FRA-CLI-09 packaged proof).

Usage: ``python packaging/smoke_exe.py <exe> [--system-dir DIR ...] [--timeout SECONDS]``.

The exe runs with a scrubbed environment: PATH is System32 and System32\\Wbem only, every Python variable
is unset, and the settings file is placed in a private config dir. Before the exe starts, the smoke asserts
that python is not resolvable on that PATH. Four steps: no-python, selftest, cli-identify, cli-sweep.

PROVISIONAL (owner decisions open, see the README Packaging section): the ``--sim`` and ``--selftest``
switches, the settings file in JSON, the console exe. The CLI subcommand, command names, option flags and
exit numbers are read from ``fra.cli.PROVISIONAL_SPEC`` by key, never typed here.

Standard library only; the ``fra`` package is imported only for the spec table.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
SMOKE_SETTINGS = HERE / "smoke_settings.json"
SIM_SWITCH = "--sim"  # PROVISIONAL, same name as fra.app.SIM_SWITCH
SELFTEST_SWITCH = "--selftest"  # PROVISIONAL, same name as fra.app.SELFTEST_SWITCH
DEFAULT_TIMEOUT_S = 300.0
_PYTHON_VARS = ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE", "VIRTUAL_ENV", "CONDA_PREFIX")
_KEPT = ("SystemRoot", "windir", "TEMP", "TMP", "QT_QPA_PLATFORM")
_PYTHON_NAMES = ("python", "python3", "py")


@dataclass(frozen=True)
class StepResult:
    name: str
    ok: bool
    returncode: int | None
    detail: str


@dataclass
class SmokeReport:
    steps: list[StepResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.steps) and all(s.ok for s in self.steps)

    def as_dict(self) -> dict[str, object]:
        return {"ok": self.ok, "steps": [
            {"name": s.name, "ok": s.ok, "returncode": s.returncode, "detail": s.detail} for s in self.steps]}


def _get_ci(env: Mapping[str, str], key: str) -> str | None:
    """Case-insensitive lookup: dict(os.environ) on Windows has upper-case keys (SYSTEMROOT), which the exe needs."""
    for k, v in env.items():
        if k.lower() == key.lower():
            return v
    return None


def windows_system_dirs(env: Mapping[str, str] | None = None) -> list[str]:
    root = _get_ci(env if env is not None else os.environ, "SystemRoot") or "C:\\Windows"
    # Not the SystemRoot folder itself: the runner image keeps the Python launcher (py.exe) there.
    return [f"{root}\\System32", f"{root}\\System32\\Wbem"]


def scrubbed_env(base_env: Mapping[str, str], system_dirs: Sequence[str],
                 config_dir: Path | str) -> dict[str, str]:
    env = {k: v for k in _KEPT if (v := _get_ci(base_env, k)) is not None}
    env["PATH"] = os.pathsep.join(system_dirs)
    env["APPDATA"] = str(config_dir)
    env["XDG_CONFIG_HOME"] = str(config_dir)
    return env


def find_python(env: Mapping[str, str]) -> str | None:
    """First python-like file on env PATH (the exact env the exe will get), or None."""
    for directory in (env.get("PATH") or "").split(os.pathsep):
        if not directory:
            continue
        for name in _PYTHON_NAMES:
            for candidate in (name, name + ".exe"):
                path = Path(directory) / candidate
                if path.is_file() and os.access(path, os.X_OK):
                    return str(path)
    return None


def python_resolvable(env: Mapping[str, str]) -> bool:
    return find_python(env) is not None


def _json_object(text: str) -> dict[str, object] | None:
    try:
        doc = json.loads(text)
    except ValueError:
        return None
    return doc if isinstance(doc, dict) else None


def _tail(text: str) -> str:
    return text.strip()[-300:]


def _run(name: str, cmd: list[str], env: dict[str, str], timeout: float, expect: int,
         check_json: bool = False, settings_points: int | None = None) -> StepResult:
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, check=False)
    except subprocess.TimeoutExpired:
        return StepResult(name, False, None, f"timed out after {timeout:g} s")
    except OSError as exc:
        return StepResult(name, False, None, f"cannot start: {exc}")
    if cp.returncode != expect:
        detail = f"exit {cp.returncode}, expected {expect}: {_tail(cp.stderr)}"
        return StepResult(name, False, cp.returncode, detail)
    if check_json:
        doc = _json_object(cp.stdout)
        if doc is None:
            detail = f"stdout is not one JSON object: {_tail(cp.stdout)}"
            return StepResult(name, False, cp.returncode, detail)
        if settings_points is None:
            if not doc.get("detail"):
                return StepResult(name, False, cp.returncode, "JSON has no non-empty detail")
        elif doc.get("ok") is not True or doc.get("pointCount") != settings_points:
            detail = f"JSON ok={doc.get('ok')} pointCount={doc.get('pointCount')}"
            return StepResult(name, False, cp.returncode, detail)
    return StepResult(name, True, cp.returncode, "ok")


def _point_count(settings_file: Path) -> int:
    from fra.settings import load
    from fra.sweep import sweep_frequencies

    s = load(settings_file)
    assert s.startFrequency and s.stopFrequency and s.pointsPerDecade
    return len(sweep_frequencies(s.startFrequency, s.stopFrequency, s.pointsPerDecade))


def run_smoke(exe: Path | str, *, system_dirs: Sequence[str] | None = None,
              timeout: float = DEFAULT_TIMEOUT_S,
              base_env: Mapping[str, str] | None = None) -> SmokeReport:
    from fra.cli import PROVISIONAL_SPEC as spec
    from fra.contracts import CliCommand, CliExitCode

    base = dict(base_env if base_env is not None else os.environ)
    dirs = list(system_dirs) if system_dirs is not None else windows_system_dirs(base)
    report = SmokeReport()
    config_dir = Path(tempfile.mkdtemp(prefix="fra-smoke-"))
    try:
        env = scrubbed_env(base, dirs, config_dir)
        found = find_python(env)
        report.steps.append(StepResult("no-python", found is None, None,
                                       f"python is resolvable on the scrubbed PATH: {found}" if found
                                       else f"python is not resolvable on the scrubbed PATH {env['PATH']}"))
        if found:
            return report
        (config_dir / "fra").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SMOKE_SETTINGS, config_dir / "fra" / "settings.json")
        success = int(spec.exit_codes[CliExitCode.success])
        cli = [str(exe), SIM_SWITCH, spec.subcommand]
        report.steps.append(_run("selftest", [str(exe), SIM_SWITCH, SELFTEST_SWITCH], env, timeout, 0))
        report.steps.append(_run("cli-identify", [*cli, spec.commands[CliCommand.identify]], env, timeout,
                                 success, check_json=True))
        sweep = [*cli, spec.commands[CliCommand.sweep], spec.options["settingsFile"], str(SMOKE_SETTINGS)]
        report.steps.append(_run("cli-sweep", sweep, env, timeout, success, check_json=True,
                                 settings_points=_point_count(SMOKE_SETTINGS)))
    finally:
        shutil.rmtree(config_dir, ignore_errors=True)
    return report


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Smoke run of the built single exe with a scrubbed environment.")
    ap.add_argument("exe")
    ap.add_argument("--system-dir", action="append", dest="system_dirs", default=None)
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)
    ns = ap.parse_args(argv)
    exe = Path(ns.exe)
    report = run_smoke(exe, system_dirs=ns.system_dirs, timeout=ns.timeout)
    print(json.dumps(report.as_dict(), indent=2))
    digest = _sha256(exe) if exe.is_file() else "none (exe not found)"
    print(f"sha256 {exe.name} {digest}", file=sys.stderr)
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
