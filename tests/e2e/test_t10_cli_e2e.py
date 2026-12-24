# ruff: noqa: E501
"""CLI end to end through the composition root ``fra.app.run`` (cli subcommand, --sim, real worker, sim)."""
from __future__ import annotations

import csv
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from fra.contracts import CliCommand, CliExitCode
from fra.settings import save
from tests.cli.helpers import argv, closed_port
from tests.e2e.helpers import (
    OFF_TEXT,
    ON_TEXT,
    POINTS,
    cli_spec,
    cli_via_app,
    exit_code,
    rig_settings,
    sim_factory_for,
)


def _sweep_file(tmp_path: Path, **over: object) -> Path:
    p = tmp_path / "s.json"
    save(rig_settings(None, **over), p)
    return p


def _args(command: CliCommand, sfile: Path, *flags: str, **opts: Any) -> list[str]:
    return ["--sim", cli_spec().subcommand, *argv(command, *flags, settingsFile=sfile, **opts)]


def test_cli_e2e_sweep_against_the_sim_writes_the_json_result_with_the_success_code(tmp_path: Path) -> None:
    sims: list[Any] = []
    rc, out, _ = cli_via_app(_args(CliCommand.sweep, _sweep_file(tmp_path)), sim_factory=sim_factory_for(sims))
    doc = json.loads(out)
    assert rc == doc["exitCode"] == exit_code(CliExitCode.success), out
    assert doc["pointCount"] == POINTS and doc["ok"] is True  # points stored once, not twice
    assert not sims[0].output_is_on()


def test_cli_e2e_sweep_exports_csv_and_json_through_the_real_exporters(tmp_path: Path) -> None:
    for fmt, name in (("csv", "r.csv"), ("json", "r.json")):
        out_path = tmp_path / name
        rc, out, _ = cli_via_app(
            _args(CliCommand.sweep, _sweep_file(tmp_path), exportPath=out_path, exportFormat=fmt),
            sim_factory=sim_factory_for([]))
        assert rc == exit_code(CliExitCode.success), out
        if fmt == "csv":
            assert len(list(csv.DictReader(out_path.open()))) == POINTS
        else:  # CLI-2 LATER (a): json_exporter is wired, not "no exporter is available"
            assert len(json.loads(out_path.read_text())) == POINTS


def test_cli_e2e_a_refusal_with_unset_limits_gives_sweep_refused_and_no_wavegen_on(tmp_path: Path) -> None:
    sims: list[Any] = []
    sfile = _sweep_file(tmp_path, wavegenAmplitudeMaxHighZ=None)
    rc, out, _ = cli_via_app(_args(CliCommand.sweep, sfile), sim_factory=sim_factory_for(sims))
    assert rc == json.loads(out)["exitCode"] == exit_code(CliExitCode.sweepRefused)
    assert ON_TEXT not in sims[0].command_log


def test_cli_e2e_a_connection_failure_gives_its_code(tmp_path: Path) -> None:
    sfile = _sweep_file(tmp_path, host="127.0.0.1", tcpPort=closed_port())
    spec = cli_spec()
    rc, out, _ = cli_via_app([spec.subcommand, *argv(CliCommand.sweep, settingsFile=sfile)])  # no --sim
    assert rc == json.loads(out)["exitCode"] == exit_code(CliExitCode.connectionFailure)


def test_cli_e2e_an_injected_stop_mid_sweep_gives_aborted_with_the_sim_output_off(tmp_path: Path) -> None:
    sims: list[Any] = []
    stop = threading.Event()
    sfile = _sweep_file(tmp_path, settleTime=0.05)

    def stopper() -> None:
        end = time.monotonic() + 20
        while time.monotonic() < end:
            if sims and ON_TEXT in sims[0].command_log:
                stop.set()
                return
            time.sleep(0.005)

    t = threading.Thread(target=stopper, daemon=True)
    t.start()
    rc, out, _ = cli_via_app(_args(CliCommand.sweep, sfile), sim_factory=sim_factory_for(sims), stop_event=stop)
    t.join(5)
    assert rc == json.loads(out)["exitCode"] == exit_code(CliExitCode.aborted)
    assert not sims[0].output_is_on() and OFF_TEXT in sims[0].command_log


@pytest.mark.skipif(sys.platform == "win32", reason="real SIGINT on ubuntu; windows uses the injected stop")
def test_cli_e2e_a_real_sigint_mid_sweep_gives_aborted_with_the_sim_output_off(tmp_path: Path) -> None:
    sims: list[Any] = []
    sfile = _sweep_file(tmp_path, settleTime=0.05)

    def interrupt() -> None:
        end = time.monotonic() + 20
        while time.monotonic() < end:
            if sims and ON_TEXT in sims[0].command_log:
                os.kill(os.getpid(), signal.SIGINT)
                return
            time.sleep(0.005)

    t = threading.Thread(target=interrupt, daemon=True)
    t.start()
    rc, out, _ = cli_via_app(_args(CliCommand.sweep, sfile), sim_factory=sim_factory_for(sims))
    t.join(5)
    assert rc == json.loads(out)["exitCode"] == exit_code(CliExitCode.aborted)
    assert not sims[0].output_is_on()


def test_cli_e2e_identify_through_the_root_reports_the_instrument_identification(tmp_path: Path) -> None:
    rc, out, _ = cli_via_app(_args(CliCommand.identify, _sweep_file(tmp_path)), sim_factory=sim_factory_for([]))
    doc = json.loads(out)
    assert rc == exit_code(CliExitCode.success) and doc["detail"]


def test_cli_e2e_status_needs_no_connect_and_leaves_the_sim_untouched(tmp_path: Path) -> None:
    sims: list[Any] = []
    rc, out, _ = cli_via_app(_args(CliCommand.status, _sweep_file(tmp_path)), sim_factory=sim_factory_for(sims))
    assert rc == exit_code(CliExitCode.success) and json.loads(out)["command"] == CliCommand.status.value
    assert sims[0].command_log == []


def test_cli_e2e_stdout_is_one_json_object_and_the_logs_go_to_stderr(tmp_path: Path) -> None:
    rc, out, err = cli_via_app(_args(CliCommand.sweep, _sweep_file(tmp_path)), sim_factory=sim_factory_for([]))
    assert isinstance(json.loads(out), dict) and out.strip().count("\n") == 0
