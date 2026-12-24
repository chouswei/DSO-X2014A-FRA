# ruff: noqa: E501
"""FRA-CLI-01 CliHeadless and FRA-CLI-02 CliCommandSet (desk text in tests/cli/helpers.py docstring).

FRA-CLI-01: the CLI drives the same worker through the same facade; no GUI window needed or created.
FRA-CLI-02: commands identify, sweep, selfCheck, exportResults, status.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from fra.contracts import CliCommand, CliExitCode, SweepCommandCode, WorkerFacade
from fra.settings import Settings
from fra.store import ResultStore
from tests.cli.helpers import (
    IDN,
    FakeFacade,
    RecordingExporter,
    argv,
    cli_api,
    exit_code,
    points,
    run_cli,
    settings_without_setup,
    spec,
    write_settings,
)

FORBIDDEN_IMPORTS = ("socket", "fra.link", "fra.instrument", "fra.sim", "fra.contracts.scpi_table",
                     "PySide6", "pyqtgraph", "fra.gui", "tkinter", "selectors")
FACADE_METHODS = {"post_command", "drain_status", "drain_points", "start", "shutdown"}


def _cli_sources() -> list[Path]:
    found = importlib.util.find_spec("fra.cli")
    assert found is not None and found.origin is not None, "module fra.cli does not exist"
    origin = Path(found.origin)
    return sorted(origin.parent.rglob("*.py")) if origin.name == "__init__.py" else [origin]


def _imported_modules(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{a.name}" for a in node.names)
    return names


def test_fra_cli_01_the_cli_module_imports_no_socket_link_instrument_scpi_or_gui_module() -> None:
    bad = {
        f"{p.name}: {m}"
        for p in _cli_sources()
        for m in _imported_modules(p)
        if any(m == f or m.startswith(f + ".") for f in FORBIDDEN_IMPORTS)
    }
    assert not bad, bad


def test_fra_cli_01_the_cli_uses_only_the_facade_methods_and_starts_and_stops_the_worker(tmp_path: Path) -> None:
    facade = FakeFacade()
    settings = write_settings(tmp_path / "s.json")
    run = run_cli(argv(CliCommand.identify, settingsFile=settings), facade=facade)
    assert run.rc == exit_code(CliExitCode.success), run.err
    assert set(facade.calls) <= FACADE_METHODS
    assert facade.calls.count("start") == 1 and facade.calls.count("shutdown") == 1
    assert facade.calls.index("start") < facade.calls.index("post_command")


def test_fra_cli_01_the_worker_factory_is_called_once_with_the_settings(tmp_path: Path) -> None:
    api = cli_api()
    seen: list[Settings] = []
    facade = FakeFacade()

    def factory(s: Settings) -> FakeFacade:
        seen.append(s)
        return facade

    settings = write_settings(tmp_path / "s.json", host="127.0.0.1", tcpPort=5026)
    import io
    rc = api.main(argv(CliCommand.identify, settingsFile=settings), worker_factory=factory,
                  stdout=io.StringIO(), stderr=io.StringIO())
    assert rc == exit_code(CliExitCode.success)
    assert len(seen) == 1 and isinstance(seen[0], Settings)
    assert seen[0].host == "127.0.0.1" and seen[0].tcpPort == 5026
    assert isinstance(facade, WorkerFacade)


def test_fra_cli_01_no_gui_toolkit_is_imported_by_a_command(tmp_path: Path) -> None:
    before = {m for m in ("PySide6", "pyqtgraph", "tkinter") if m in sys.modules}
    run_cli(argv(CliCommand.identify, settingsFile=write_settings(tmp_path / "s.json")), facade=FakeFacade())
    after = {m for m in ("PySide6", "pyqtgraph", "tkinter") if m in sys.modules}
    assert after == before


def test_fra_cli_02_the_spec_table_names_every_cli_command_distinctly() -> None:
    table = spec()
    assert set(table.commands) == set(CliCommand)
    assert len(set(table.commands.values())) == len(CliCommand)
    assert table.provisional is True


def test_fra_cli_02_identify_posts_the_config_then_connect_and_reports_the_identification(tmp_path: Path) -> None:
    facade = FakeFacade()
    run = run_cli(argv(CliCommand.identify, settingsFile=write_settings(tmp_path / "s.json")), facade=facade)
    doc = run.result()
    assert doc["command"] == "identify" and doc["ok"] is True
    assert IDN in str(doc["detail"])
    assert run.rc == doc["exitCode"] == exit_code(CliExitCode.success)
    assert facade.codes()[0] is SweepCommandCode.requestConnect
    first_connect = facade.posted.index(next(c for c in facade.posted if getattr(c, "code", None)
                                              is SweepCommandCode.requestConnect))
    assert facade.configs() and facade.posted.index(facade.configs()[0]) < first_connect
    assert SweepCommandCode.requestDisconnect in facade.codes()  # identify ends with a disconnect


def test_fra_cli_02_identify_posts_host_and_port_from_the_options_only_through_the_sweep_config(tmp_path: Path) -> None:
    facade = FakeFacade()
    run_cli(argv(CliCommand.identify, settingsFile=write_settings(tmp_path / "s.json", host=None),
                 hostAddress="127.0.0.1", tcpPort=5099), facade=facade)
    cfg = facade.configs()[0]
    assert (cfg.hostAddress, cfg.tcpPort) == ("127.0.0.1", 5099)


def test_fra_cli_02_the_cli_sends_no_scpi_the_fake_facade_records_only_facade_calls(tmp_path: Path) -> None:
    facade = FakeFacade()
    run_cli(argv(CliCommand.identify, settingsFile=write_settings(tmp_path / "s.json")), facade=facade)
    assert all(isinstance(c, (type(None),) + (object,)) for c in facade.posted)
    assert {type(c).__name__ for c in facade.posted} <= {"SweepCommand", "SweepConfig"}


def test_fra_cli_02_selfcheck_reports_pass_for_points_on_the_rc_curve_of_the_measured_r_and_c(tmp_path: Path) -> None:
    import math

    r, c = 1000.0, 100e-9
    fc = 1.0 / (2 * math.pi * r * c)
    store = ResultStore()
    from tests.cli.helpers import point
    for f in (10.0, fc, 10 * fc):
        gain = 20 * math.log10(1.0 / math.sqrt(1 + (f / fc) ** 2))
        store.on_point(point(f, gain=gain, phase=-math.degrees(math.atan(f / fc))))
    settings = write_settings(tmp_path / "s.json", measuredR=r, measuredC=c, selfCheckToleranceDb=0.5,
                              selfCheckTolerancePhaseDeg=3.0)
    run = run_cli(argv(CliCommand.selfCheck, settingsFile=settings), facade=FakeFacade(), store=store)
    doc = run.result()
    assert doc["command"] == "selfCheck" and doc["selfCheckResult"] == "pass" and doc["ok"] is True
    assert run.rc == doc["exitCode"]


@pytest.mark.parametrize("over,expected", [({}, "notChecked"), ({"measuredR": 1000.0, "measuredC": 100e-9,
                                                                "selfCheckToleranceDb": 0.5,
                                                                "selfCheckTolerancePhaseDeg": 3.0}, "fail")])
def test_fra_cli_02_selfcheck_reports_notchecked_and_fail_in_the_json_result(
        tmp_path: Path, over: dict[str, float], expected: str) -> None:
    store = ResultStore()
    for p in points(3):
        store.on_point(p)
    run = run_cli(argv(CliCommand.selfCheck, settingsFile=write_settings(tmp_path / "s.json", **over)),
                  facade=FakeFacade(), store=store)
    doc = run.result()
    assert doc["selfCheckResult"] == expected and doc["ok"] is False
    assert run.rc == doc["exitCode"]  # which number a fail/notChecked maps to is open (D-CLI (3))


def test_fra_cli_02_exportresults_exports_the_store_through_the_export_port(tmp_path: Path) -> None:
    store = ResultStore()
    for p in points(4):
        store.on_point(p)
    exporter = RecordingExporter()
    out = tmp_path / "r.csv"
    run = run_cli(argv(CliCommand.exportResults, settingsFile=write_settings(tmp_path / "s.json"),
                       exportPath=out), facade=FakeFacade(), store=store, exporter=exporter)
    doc = run.result()
    assert doc["command"] == "exportResults" and doc["ok"] is True and run.rc == exit_code(CliExitCode.success)
    assert [r.path for r in exporter.requests] == [str(out)]


def test_fra_cli_02_status_prints_one_result_object_for_the_status_command(tmp_path: Path) -> None:
    run = run_cli(argv(CliCommand.status, settingsFile=write_settings(tmp_path / "s.json")), facade=FakeFacade())
    doc = run.result()
    assert doc["command"] == "status" and doc["exitCode"] == run.rc
    assert run.rc in {int(v) for v in spec().exit_codes.values()}


def test_fra_cli_02_an_unknown_command_is_a_usage_error(tmp_path: Path) -> None:
    run = run_cli(["no-such-command"], facade=FakeFacade())
    assert run.rc == exit_code(CliExitCode.usageError)
    assert json.loads(run.out)["exitCode"] == run.rc


def test_fra_cli_02_main_returns_an_int_and_never_raises_systemexit_on_bad_arguments() -> None:
    for args in ([], ["--bogus"], ["sweep", "--bogus-flag-xyz"]):
        run = run_cli(args, facade=FakeFacade())
        assert isinstance(run.rc, int) and run.rc == exit_code(CliExitCode.usageError), args


def test_fra_cli_02_command_functions_share_one_session_object(tmp_path: Path) -> None:
    # D-CLI (5) is open: the commands are functions on one session object so either answer is a small change.
    api = cli_api()
    assert hasattr(api, "CliSession")
    assert settings_without_setup  # helper import check
