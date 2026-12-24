# ruff: noqa: E501
"""FRA-CLI-09 (the CLI ships in the single exe: a subcommand of one entry point), --sim and --selftest."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from fra.contracts import CliCommand, CliExitCode
from fra.settings import Settings
from tests.cli.helpers import closed_port
from tests.e2e.helpers import (
    OFF_TEXT,
    ON_TEXT,
    POINTS,
    app,
    cli_spec,
    cli_via_app,
    exit_code,
    rig_settings,
    sim_factory_for,
)

SRC = str(Path(__file__).resolve().parents[2] / "src")


def _module(code: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = {"PYTHONPATH": SRC, "PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")}
    return subprocess.run([sys.executable, "-c", code, *args], env=env, capture_output=True, text=True, timeout=60)


_RUN_MAIN_NO_GUI_TOOLKIT = (
    "import sys, runpy\n"
    "for m in ('PySide6', 'pyqtgraph', 'tkinter'): sys.modules[m] = None\n"
    "sys.argv = ['fra'] + sys.argv[1:]\n"
    "runpy.run_module('fra', run_name='__main__')\n"
)


def test_fra_cli_09_python_m_fra_with_the_cli_subcommand_runs_the_cli_with_no_gui_toolkit() -> None:
    spec = cli_spec()
    proc = _module(_RUN_MAIN_NO_GUI_TOOLKIT, spec.subcommand, spec.commands[CliCommand.status])
    assert proc.returncode == exit_code(CliExitCode.success), proc.stderr
    doc = json.loads(proc.stdout)  # ONE JSON object on stdout (FRA-CLI-04), the same CLI as fra.cli.main
    assert doc["command"] == CliCommand.status.value and doc["exitCode"] == proc.returncode


def test_fra_cli_09_python_m_fra_returns_the_cli_exit_code_of_a_usage_error() -> None:
    spec = cli_spec()
    proc = _module(_RUN_MAIN_NO_GUI_TOOLKIT, spec.subcommand, "no-such-command")
    assert proc.returncode == exit_code(CliExitCode.usageError)
    assert json.loads(proc.stdout)["exitCode"] == proc.returncode


def test_fra_cli_09_the_entry_point_is_one_module_for_the_gui_and_the_cli() -> None:
    main_py = Path(SRC) / "fra" / "__main__.py"
    assert main_py.is_file()
    text = main_py.read_text()
    assert "fra.app" in text or "from fra import app" in text or "from .app" in text


def test_fra_cli_09_the_cli_subcommand_name_is_read_from_the_cli_spec_table_not_hard_coded() -> None:
    text = (Path(SRC) / "fra" / "app.py").read_text()
    assert "PROVISIONAL_SPEC" in text or ".subcommand" in text
    assert '"cli"' not in text and "'cli'" not in text


# --- --sim ------------------------------------------------------------------------------------------------
def test_t10_sim_flag_points_the_gui_settings_at_a_running_sim_and_stops_it_afterwards() -> None:
    seen: list[Any] = []
    sims: list[Any] = []

    def runner(w: Any) -> int:
        vals = w.controller.setup_values
        seen.append((vals["host"], vals["tcpPort"]))
        return 0

    rc = app().run(["--sim"], settings=rig_settings(None, host="127.0.0.1", tcpPort=closed_port()), gui_runner=runner,
                   sim_factory=sim_factory_for(sims))
    assert rc == 0 and len(sims) == 1
    assert seen == [(sims[0].host, sims[0].port)] and sims[0].host in ("127.0.0.1", "localhost")


def test_t10_sim_flag_applies_to_the_cli_too_and_a_sweep_runs_against_the_sim(tmp_path: Path) -> None:
    from tests.cli.helpers import argv, settings_without_setup
    sims: list[Any] = []
    spec = cli_spec()
    # host/port in the file point nowhere; --sim must win
    sfile = settings_without_setup(tmp_path / "s.json", None, host="127.0.0.1", tcpPort=closed_port())
    args = ["--sim", spec.subcommand, *argv(CliCommand.identify, settingsFile=sfile)]
    rc, out, _err = cli_via_app(args, sim_factory=sim_factory_for(sims))
    assert rc == exit_code(CliExitCode.success), out
    assert json.loads(out)["command"] == CliCommand.identify.value
    assert sims and sims[0].host in ("127.0.0.1", "localhost")


# --- --selftest -------------------------------------------------------------------------------------------
def test_t10_selftest_runs_a_headless_sweep_on_the_sim_and_exits_0() -> None:
    sims: list[Any] = []
    rc = app().run(["--selftest"], settings=rig_settings(None, autoScale=True), sim_factory=sim_factory_for(sims))
    assert rc == 0
    log = sims[0].command_log
    assert ON_TEXT in log and OFF_TEXT in log  # a sweep ran
    assert not sims[0].output_is_on()
    assert sum(1 for c in log if c.startswith(":WGEN:FREQuency ")) >= POINTS


def test_t10_selftest_exits_1_when_the_sweep_is_refused_and_sends_no_wavegen_on() -> None:
    sims: list[Any] = []
    rc = app().run(["--selftest"], settings=rig_settings(None, wavegenAmplitudeMaxHighZ=None),
                   sim_factory=sim_factory_for(sims))
    assert rc == 1
    assert ON_TEXT not in sims[0].command_log


def test_t10_selftest_does_not_open_the_gui() -> None:
    called: list[Any] = []
    app().run(["--selftest"], settings=Settings(), gui_runner=lambda w: called.append(w) or 0,
              sim_factory=sim_factory_for([]))
    assert called == []
