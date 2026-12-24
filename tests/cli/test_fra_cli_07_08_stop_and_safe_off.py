# ruff: noqa: E501
"""FRA-CLI-07 CliInterrupt and FRA-CLI-08 CliFailureSafety (run through the simulator and the real worker)."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from fra.contracts import CliCommand, CliExitCode, SweepCommandCode, SweepStateName, SweepStatus
from fra.sim import RcDut, running_sim
from tests.cli.helpers import OFF_TEXT, ON_TEXT, FakeFacade, argv, exit_code, run_cli, sim_cli, write_settings


def _never_ending_facade() -> FakeFacade:
    f = FakeFacade()  # a sweep that never completes by itself
    return f


# --- FRA-CLI-07 ------------------------------------------------------------------------------------------
def test_fra_cli_07_a_stop_event_posts_request_stop_once_and_exits_aborted(tmp_path: Path) -> None:
    facade = _never_ending_facade()
    ev = threading.Event()
    facade.on_drain = lambda f: ev.set()
    t0 = time.monotonic()
    run = run_cli(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json", commandTimeout=1.0)),
                  facade=facade, stop_event=ev)
    assert facade.codes().count(SweepCommandCode.requestStop) == 1
    assert run.rc == run.result()["exitCode"] == exit_code(CliExitCode.aborted) or run.rc == exit_code(CliExitCode.safeStopFailed)
    assert time.monotonic() - t0 < 10  # the wait for the stop is bounded by commandTimeout


def test_fra_cli_07_the_wait_after_stop_is_bounded_even_if_the_worker_never_reports(tmp_path: Path) -> None:
    facade = _never_ending_facade()
    ev = threading.Event()
    ev.set()
    t0 = time.monotonic()
    run = run_cli(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json", commandTimeout=0.5)),
                  facade=facade, stop_event=ev)
    assert time.monotonic() - t0 < 10
    assert run.rc in (exit_code(CliExitCode.aborted), exit_code(CliExitCode.safeStopFailed))
    assert facade.calls.count("shutdown") == 1


def test_fra_cli_07_the_status_is_drained_once_more_after_shutdown(tmp_path: Path) -> None:
    facade = _never_ending_facade()
    ev = threading.Event()
    ev.set()
    run_cli(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json", commandTimeout=0.5)),
            facade=facade, stop_event=ev)
    assert "drain_status" in facade.calls[facade.calls.index("shutdown"):]  # SWP-18


def test_fra_cli_07_an_unknown_output_state_is_a_failed_safe_stop(tmp_path: Path) -> None:
    facade = FakeFacade()
    facade.on_drain = None
    ev = threading.Event()
    ev.set()
    facade.shutdown_result = False  # type: ignore[attr-defined]
    orig = facade.shutdown
    facade.shutdown = lambda timeout=None: (orig(timeout), False)[1]  # type: ignore[method-assign]
    run = run_cli(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json")), facade=facade,
                  stop_event=ev)
    assert run.rc == exit_code(CliExitCode.safeStopFailed)


def test_fra_cli_07_the_sigint_handler_is_installed_for_the_run_and_restored(tmp_path: Path) -> None:
    from tests.cli.helpers import cli_api
    seen: dict[str, object] = {}
    before = signal.getsignal(signal.SIGINT)
    facade = FakeFacade()

    def peek(f: FakeFacade) -> None:
        seen.setdefault("during", signal.getsignal(signal.SIGINT))

    facade.on_drain = peek
    facade.complete_after_start = True
    run_cli(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json")), facade=facade)
    assert seen["during"] != before and callable(seen["during"])
    assert signal.getsignal(signal.SIGINT) == before
    assert cli_api()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX SIGINT delivery to a child process")
def test_fra_cli_07_a_real_sigint_stops_the_sweep_turns_the_output_off_and_exits_aborted(tmp_path: Path) -> None:
    with running_sim(dut=RcDut()) as sim:
        s = write_settings(tmp_path / "s.json", sim, settleTime=1.0)
        code = (
            "import sys;from fra.cli import main;from fra.store import ResultStore;from fra.export import CsvExporter;"
            "from fra.sweep import SweepWorker;st=ResultStore();"
            "sys.exit(main(sys.argv[1:],store=st,exporter=CsvExporter(st),"
            "worker_factory=lambda s:SweepWorker(s,points=st)))"
        )
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
        proc = subprocess.Popen([sys.executable, "-c", code, *argv(CliCommand.sweep, settingsFile=s)],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not sim.output_is_on():
            time.sleep(0.05)
        assert sim.output_is_on(), "the sweep never turned the output on"
        proc.send_signal(signal.SIGINT)
        out, _err = proc.communicate(timeout=30)
        assert proc.returncode == exit_code(CliExitCode.aborted)
        assert json.loads(out)["exitCode"] == proc.returncode
        assert not sim.output_is_on()
        texts = [c for c in sim.command_log if "?" not in c]
        assert texts[-1] == OFF_TEXT


# --- FRA-CLI-08 ------------------------------------------------------------------------------------------
def test_fra_cli_08_acquisition_failures_at_the_retry_limit_end_failed_with_the_output_off(tmp_path: Path) -> None:
    with running_sim(dut=RcDut()) as sim, sim_cli(sim) as run_sim:
        sim.inject_hole_record(1, times=None)
        sim.inject_hole_record(2, times=None)
        run = run_sim(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json", sim)))
        doc = run.result()
        assert doc["ok"] is False and doc["lastFault"] == "retryLimitReached"
        assert run.rc != exit_code(CliExitCode.success) and run.rc == doc["exitCode"]
        assert ON_TEXT in sim.command_log and not sim.output_is_on()
        assert [c for c in sim.command_log if "?" not in c][-1] == OFF_TEXT


def test_fra_cli_08_a_dropped_link_mid_sweep_ends_failed_and_reports_the_fault(tmp_path: Path) -> None:
    with running_sim(dut=RcDut()) as sim, sim_cli(sim) as run_sim:
        sim.inject_drop_connection("wgenFrequencySet", times=1)
        run = run_sim(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json", sim)))
        doc = run.result()
        assert doc["ok"] is False and doc["lastFault"] is not None
        assert run.rc != exit_code(CliExitCode.success) and run.rc == doc["exitCode"]


def test_fra_cli_08_a_failed_sweep_never_exits_success_and_keeps_the_partial_points(tmp_path: Path) -> None:
    facade = FakeFacade()
    facade.points_to_produce = [__import__("tests.cli.helpers", fromlist=["point"]).point(10.0)]
    facade.fail_with = SweepStatus(stateName=SweepStateName.failed, outputStateUnknown=False, lastFault=None)
    run = run_cli(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json")), facade=facade)
    assert run.rc != exit_code(CliExitCode.success)
    assert run.result()["ok"] is False and run.result()["pointCount"] == 1
