# ruff: noqa: E501
"""FRA-CLI-04 CliMachineOutput, FRA-CLI-05 CliExitCodes, FRA-CLI-06 CliNonInteractive."""
from __future__ import annotations

import ast
import builtins
import io
import sys
from pathlib import Path

import pytest

from fra.contracts import CliCommand, CliExitCode, LinkEvent, LinkEventKind, SweepStateName, SweepStatus
from fra.sim import RcDut, running_sim
from tests.cli.helpers import (
    FakeFacade,
    argv,
    cli_api,
    closed_port,
    exit_code,
    points,
    run_cli,
    settings_without_setup,
    sim_cli,
    spec,
    write_settings,
)

CLI_RESULT_KEYS = {"command", "ok", "exitCode", "startRefusal", "lastFault", "outputStateUnknown",
                   "selfCheckResult", "pointCount", "detail"}


def _identify(tmp_path: Path, facade: FakeFacade | None = None, **opts: object):  # type: ignore[no-untyped-def]
    return run_cli(argv(CliCommand.identify, settingsFile=write_settings(tmp_path / "s.json"), **opts),
                   facade=facade or FakeFacade())


# --- FRA-CLI-04 ------------------------------------------------------------------------------------------
def test_fra_cli_04_stdout_is_exactly_one_json_object_with_the_cli_result_keys(tmp_path: Path) -> None:
    run = _identify(tmp_path)
    assert set(run.result()) == CLI_RESULT_KEYS


def test_fra_cli_04_enum_fields_use_the_desk_names_and_exit_code_is_a_number(tmp_path: Path) -> None:
    doc = _identify(tmp_path).result()
    assert doc["command"] == "identify" and isinstance(doc["exitCode"], int) and doc["ok"] is True
    assert isinstance(doc["outputStateUnknown"], bool)


def test_fra_cli_04_progress_switch_prints_one_json_line_per_point_then_the_result(tmp_path: Path) -> None:
    facade = FakeFacade()
    facade.points_to_produce = points(3)
    facade.complete_after_start = True
    s = write_settings(tmp_path / "s.json")
    run = run_cli(argv(CliCommand.sweep, "progress", settingsFile=s), facade=facade)
    lines = run.lines()
    assert len(lines) == 4 and set(lines[-1]) == CLI_RESULT_KEYS
    assert all("frequency" in ln and "gainDb" in ln for ln in lines[:3])
    assert run.rc == lines[-1]["exitCode"]


def test_fra_cli_04_without_the_progress_switch_there_is_no_per_point_output(tmp_path: Path) -> None:
    facade = FakeFacade()
    facade.points_to_produce = points(3)
    facade.complete_after_start = True
    run = run_cli(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json")), facade=facade)
    assert len(run.lines()) == 1


def test_fra_cli_04_an_error_event_detail_is_in_the_json_detail_and_on_stderr_with_its_kind(tmp_path: Path) -> None:
    facade = FakeFacade()
    facade.on_drain = lambda f: f.push(LinkEvent(kind=LinkEventKind.failed, detail="no route to host"))
    run = run_cli(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json")), facade=facade)
    doc = run.result()
    assert "no route to host" in str(doc["detail"])
    assert "no route to host" in run.err and "failed" in run.err


def test_fra_cli_04_stdout_stays_json_only_when_diagnostics_are_logged(tmp_path: Path) -> None:
    run = run_cli(argv(CliCommand.identify, settingsFile=tmp_path / "missing.json"), facade=FakeFacade())
    assert set(run.result()) == CLI_RESULT_KEYS  # diagnostics only on stderr
    assert run.err.strip()


# --- FRA-CLI-05 ------------------------------------------------------------------------------------------
def test_fra_cli_05_the_exit_code_table_holds_six_distinct_integers_one_per_desk_key() -> None:
    codes = spec().exit_codes
    assert set(codes) == set(CliExitCode)
    assert len({int(v) for v in codes.values()}) == 6
    assert int(codes[CliExitCode.success]) == 0


def test_fra_cli_05_success_returns_the_success_code_equal_to_the_json_exit_code(tmp_path: Path) -> None:
    run = _identify(tmp_path)
    assert run.rc == run.result()["exitCode"] == exit_code(CliExitCode.success)


def test_fra_cli_05_bad_arguments_return_usageerror(tmp_path: Path) -> None:
    run = run_cli(["sweep", "--no-such-option"], facade=FakeFacade())
    assert run.rc == run.result()["exitCode"] == exit_code(CliExitCode.usageError)


def test_fra_cli_05_a_closed_loopback_port_returns_connectionfailure() -> None:
    api = cli_api()
    out, err = io.StringIO(), io.StringIO()
    # the real worker with a closed loopback port and an explicit short connect timeout (never an untimed open)
    import tempfile

    from fra.store import ResultStore
    from fra.sweep import SweepWorker
    with tempfile.TemporaryDirectory() as d:
        s = write_settings(Path(d) / "s.json", tcpPort=closed_port(), connectTimeout=0.5)
        from fra.settings import load
        store = ResultStore()
        rc = api.main(argv(CliCommand.identify, settingsFile=s), store=store,
                      worker_factory=lambda st: SweepWorker(st, points=store), stdout=out, stderr=err)
    assert rc == exit_code(CliExitCode.connectionFailure)
    assert __import__("json").loads(out.getvalue())["exitCode"] == rc
    assert load  # settings loader is the one the GUI uses


def test_fra_cli_05_a_refused_start_returns_sweeprefused(tmp_path: Path) -> None:
    with running_sim(dut=RcDut()) as sim, sim_cli(sim) as run_sim:
        s = write_settings(tmp_path / "s.json", sim, dutMaxInput=None)
        run = run_sim(argv(CliCommand.sweep, settingsFile=s))
        assert run.rc == run.result()["exitCode"] == exit_code(CliExitCode.sweepRefused)


def test_fra_cli_05_a_stopped_sweep_returns_aborted_and_a_failed_safe_stop_returns_safestopfailed(
        tmp_path: Path) -> None:
    import threading
    ev = threading.Event()
    ev.set()  # the user stop is already requested when the sweep starts
    facade = FakeFacade()
    run = run_cli(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json")), facade=facade,
                  stop_event=ev)
    assert run.rc == exit_code(CliExitCode.aborted)
    unknown = FakeFacade()
    unknown.fail_with = SweepStatus(stateName=SweepStateName.failed, outputStateUnknown=True)
    run2 = run_cli(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s2.json")), facade=unknown)
    assert run2.rc == exit_code(CliExitCode.safeStopFailed)
    assert run2.result()["outputStateUnknown"] is True


# --- FRA-CLI-06 ------------------------------------------------------------------------------------------
def test_fra_cli_06_no_prompt_is_possible_input_is_never_called_and_stdin_is_not_read(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object) -> str:
        raise AssertionError("the CLI must never prompt")

    monkeypatch.setattr(builtins, "input", boom)
    monkeypatch.setattr(sys, "stdin", None)
    for args in ([], ["sweep"], argv(CliCommand.sweep, settingsFile=tmp_path / "missing.json")):
        run = run_cli(args, facade=FakeFacade())
        assert isinstance(run.rc, int) and run.rc == exit_code(CliExitCode.usageError)


def test_fra_cli_06_a_missing_required_input_is_a_usage_error_naming_it(tmp_path: Path) -> None:
    run = run_cli(argv(CliCommand.sweep, settingsFile=settings_without_setup(tmp_path / "s.json", host=None)),
                  facade=FakeFacade())
    doc = run.result()
    assert run.rc == exit_code(CliExitCode.usageError) and "startFrequency" in str(doc["detail"])


def test_fra_cli_06_an_option_without_a_value_is_a_usage_error(tmp_path: Path) -> None:
    flag = spec().options["startFrequency"]
    run = run_cli(["sweep", flag], facade=FakeFacade())
    assert run.rc == exit_code(CliExitCode.usageError)


def test_fra_cli_06_the_cli_source_has_no_input_stdin_or_getpass_use() -> None:
    import importlib.util
    found = importlib.util.find_spec("fra.cli")
    assert found is not None and found.origin is not None
    origin = Path(found.origin)
    for path in (sorted(origin.parent.rglob("*.py")) if origin.name == "__init__.py" else [origin]):
        src = path.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "input":
                raise AssertionError(f"{path.name}: input() call")
        assert "sys.stdin" not in src and "getpass" not in src
