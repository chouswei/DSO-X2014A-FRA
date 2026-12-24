# ruff: noqa: E501
"""FRA-CLI-09 CliEntryPoint and FRA-CLI-10 CliExport."""
from __future__ import annotations

import csv
import inspect
import subprocess
import sys
from pathlib import Path

from fra.contracts import CliCommand, CliExitCode, ExportOutcome
from fra.store import ResultStore
from tests.cli.helpers import (
    FakeFacade,
    RecordingExporter,
    argv,
    cli_api,
    exit_code,
    points,
    run_cli,
    spec,
    write_settings,
)

SRC = str(Path(__file__).resolve().parents[2] / "src")


def test_fra_cli_09_main_takes_the_arguments_after_the_cli_subcommand_and_returns_an_int() -> None:
    api = cli_api()
    sig = inspect.signature(api.main)
    assert list(sig.parameters)[0] == "argv"
    assert {"worker_factory", "store", "exporter", "stdout", "stderr", "stop_event"} <= set(sig.parameters)


def test_fra_cli_09_the_provisional_spec_names_the_cli_subcommand() -> None:
    table = spec()
    assert table.subcommand == "cli" and table.provisional is True


def test_fra_cli_09_the_cli_imports_with_no_gui_toolkit_installed() -> None:
    code = ("import sys\nfor m in ('PySide6','pyqtgraph','tkinter'): sys.modules[m]=None\n"
            "import fra.cli, fra.cli as c\nassert callable(c.main)\n")
    proc = subprocess.run([sys.executable, "-c", code], env={"PYTHONPATH": SRC}, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def _prefilled(n: int) -> ResultStore:
    st = ResultStore()
    for p in points(n):
        st.on_point(p)
    return st


def test_fra_cli_10_a_csv_export_writes_a_header_and_one_row_per_point(tmp_path: Path) -> None:
    from fra.export import CsvExporter
    st = _prefilled(4)
    out = tmp_path / "r.csv"
    run = run_cli(argv(CliCommand.exportResults, settingsFile=write_settings(tmp_path / "s.json"), exportPath=out),
                  facade=FakeFacade(), store=st, exporter=CsvExporter(st))
    assert run.rc == exit_code(CliExitCode.success)
    rows = list(csv.reader(out.read_text(encoding="utf-8").splitlines()))
    assert len(rows) == 5


def test_fra_cli_10_every_export_refusal_is_reported_in_the_result_detail_by_name(tmp_path: Path) -> None:
    for outcome in ExportOutcome:
        if outcome is ExportOutcome.exported:
            continue
        run = run_cli(argv(CliCommand.exportResults, settingsFile=write_settings(tmp_path / "s.json"),
                           exportPath=tmp_path / "x.csv"),
                      facade=FakeFacade(), store=_prefilled(2), exporter=RecordingExporter(outcome))
        doc = run.result()
        assert doc["ok"] is False and outcome.value in str(doc["detail"]), outcome
        assert run.rc == doc["exitCode"] != exit_code(CliExitCode.success)  # which number is open (D-CLI)


def test_fra_cli_10_an_existing_file_is_refused_until_overwrite_is_given(tmp_path: Path) -> None:
    from fra.export import CsvExporter
    st = _prefilled(2)
    out = tmp_path / "r.csv"
    out.write_text("old", encoding="utf-8")
    base = write_settings(tmp_path / "s.json")
    first = run_cli(argv(CliCommand.exportResults, settingsFile=base, exportPath=out), facade=FakeFacade(),
                    store=st, exporter=CsvExporter(st))
    assert "refusedFileExists" in str(first.result()["detail"]) and out.read_text(encoding="utf-8") == "old"
    second = run_cli(argv(CliCommand.exportResults, "overwrite", settingsFile=base, exportPath=out),
                     facade=FakeFacade(), store=st, exporter=CsvExporter(st))
    assert second.rc == exit_code(CliExitCode.success) and out.read_text(encoding="utf-8") != "old"


def test_fra_cli_10_the_overwrite_switch_reaches_the_export_request(tmp_path: Path) -> None:
    ex = RecordingExporter()
    run_cli(argv(CliCommand.exportResults, "overwrite", settingsFile=write_settings(tmp_path / "s.json"),
                 exportPath=tmp_path / "r.csv"), facade=FakeFacade(), store=_prefilled(1), exporter=ex)
    assert ex.requests[0].overwriteConfirmed is True


def test_fra_cli_10_a_sweep_then_export_in_one_invocation_exports_the_swept_points(tmp_path: Path) -> None:
    facade = FakeFacade()
    st = ResultStore()
    facade.store = st
    facade.points_to_produce = points(3)
    facade.complete_after_start = True
    ex = RecordingExporter()
    run_cli(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json"), exportPath=tmp_path / "r.csv"),
            facade=facade, store=st, exporter=ex)
    assert len(ex.requests) == 1  # D-CLI (4): the export happens in the same invocation that swept
