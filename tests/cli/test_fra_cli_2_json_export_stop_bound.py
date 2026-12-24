# ruff: noqa: E501
"""CLI-2 red-first tests: FRA-CLI-10 JSON export, FRA-CLI-07 stop wait bound, FRA-CLI-04/05 identify failure.

Desk wording (sysml-models/models/FraModel.sysml, pin d3dc0ff):
* FRA-CLI-10 (CliExportFormats): "The exportResults command shall write the stored points as a CSV file (the
  layout of FRA-EXP-03, through the CsvExporter) or as a JSON file holding the same points with the same
  fields, and shall report each refusal as the same ExportOutcome as the GUI export (FRA-EXP-04)."
* VerifyCliExportFormats: "Pass: the CSV file equals the golden file of FRA-EXP-03, the JSON file holds the
  same points and fields, and an existing file or an empty store gives the same ExportOutcome as the GUI export."
* FRA-CLI-07 (CliAbort): "... shall wait for it no longer than the command timeout (FRA-LINK-06) and the
  off command's own timeout, and shall end with the abort exit code, or with the safe-stop failure exit code
  when the output-off command was not delivered." (VerifyCliAbort: "the process ends within the command timeout
  plus the off command timeout").
* FRA-CLI-05 / use case step (1): identify "shows the instrument identification, exit code success, or
  connectionFailure".

API THE PERFORMER MUST PROVIDE (new; the rest of fra.cli is unchanged)
----------------------------------------------------------------------
* ``fra.export.json_bytes(points) -> bytes`` and ``fra.export.JsonExporter(source, *, writer=None)``: same
  shape as ``csv_bytes`` / ``CsvExporter`` (an ``ExportPort``; same four refusals, same checks, same order:
  refusedNoPoints, refusedPathInvalid, refusedFileExists, refusedWriteFailed).
* ``fra.cli.main(..., json_exporter=None)``: a new keyword, an ``ExportPort`` used when ``--export-format json``;
  ``exporter`` is used for ``csv`` (and when no format is given). ``json`` is no longer a usage error.
  (The CLI sets ``ExportRequest(path, overwriteConfirmed)``; the contract item is not changed.)

PROVISIONAL (the desk is silent; named here, one edit if the owner decides otherwise)
-------------------------------------------------------------------------------------
JSON_SHAPE: the file is UTF-8 without BOM holding ONE JSON array, one object per stored point in store order;
each object has exactly the CSV header names as keys, in the CSV column order
(frequency_Hz, gain_dB, phase_deg, vin_V, vout_V, clipped, valid); numbers are JSON numbers, clipped and valid
are JSON booleans, and an invalid point has null for gain_dB and phase_deg (the empty CSV cells).
OFF_COMMAND_TIMEOUT: the desk has no separate off-command timeout setting; the off command's own timeout is
read as the per-command timeout (Settings.commandTimeout), so the stop wait bound is 2 * commandTimeout.
"""
from __future__ import annotations

import csv
import io
import json
import threading
import time
from pathlib import Path
from typing import Any

from fra.contracts import (
    CliCommand,
    CliExitCode,
    ExportOutcome,
    ExportPort,
    ExportRequest,
    LinkEvent,
    LinkEventKind,
    MeasurementPoint,
    SweepCommand,
    SweepCommandCode,
    SweepStateName,
    SweepStatus,
)
from fra.store import ResultStore
from tests.cli.helpers import (
    FakeFacade,
    RecordingExporter,
    argv,
    exit_code,
    run_cli,
    write_settings,
)

NAN = float("nan")
HEADER_NAMES = ["frequency_Hz", "gain_dB", "phase_deg", "vin_V", "vout_V", "clipped", "valid"]
GOLDEN_CSV = (
    b"frequency_Hz,gain_dB,phase_deg,vin_V,vout_V,clipped,valid\r\n"
    b"100.0,-0.0432137,-3.5762,0.5,0.4975,false,true\r\n"
    b"1591.5,-3.0103,-45.0,0.5,0.3535,false,true\r\n"
    b"1000000.0,,,0.0001,0.0,true,false\r\n"
)  # the golden bytes of tests/export/test_csv_export.py (FRA-EXP-03)
JSON_ROWS: list[dict[str, Any]] = [  # PROVISIONAL JSON shape, see the module doc
    {"frequency_Hz": 100.0, "gain_dB": -0.0432137, "phase_deg": -3.5762, "vin_V": 0.5, "vout_V": 0.4975,
     "clipped": False, "valid": True},
    {"frequency_Hz": 1591.5, "gain_dB": -3.0103, "phase_deg": -45.0, "vin_V": 0.5, "vout_V": 0.3535,
     "clipped": False, "valid": True},
    {"frequency_Hz": 1000000.0, "gain_dB": None, "phase_deg": None, "vin_V": 0.0001, "vout_V": 0.0,
     "clipped": True, "valid": False},
]


def _golden_points() -> list[MeasurementPoint]:
    return [
        MeasurementPoint(frequency=100.0, gainDb=-0.0432137, phaseDeg=-3.5762, vinAmpl=0.5, voutAmpl=0.4975,
                         actualFrequency=100.5),
        MeasurementPoint(frequency=1591.5, gainDb=-3.0103, phaseDeg=-45.0, vinAmpl=0.5, voutAmpl=0.3535),
        MeasurementPoint(frequency=1_000_000.0, gainDb=NAN, phaseDeg=NAN, vinAmpl=0.0001, voutAmpl=0.0,
                         clipped=True, valid=False),
    ]


def _store(pts: list[MeasurementPoint] | None = None) -> ResultStore:
    st = ResultStore()
    for p in (_golden_points() if pts is None else pts):
        st.on_point(p)
    return st


def _export(tmp_path: Path, fmt: str | None, st: ResultStore, out: Path, *flags: str,
            json_exporter: Any = None, exporter: Any = None) -> Any:
    from fra.export import CsvExporter, JsonExporter

    return run_cli(
        argv(CliCommand.exportResults, *flags, settingsFile=write_settings(tmp_path / "s.json"), exportPath=out,
             exportFormat=fmt),
        facade=FakeFacade(), store=st,
        exporter=exporter if exporter is not None else CsvExporter(st),
        json_exporter=json_exporter if json_exporter is not None else JsonExporter(st))


# --- FRA-CLI-10: the JSON exporter in fra.export ---------------------------------------------------------
def test_fra_cli_10_json_bytes_is_one_utf8_array_with_the_csv_field_names_and_values() -> None:
    from fra.export import json_bytes

    data = json_bytes(_golden_points())
    assert not data.startswith(b"\xef\xbb\xbf")
    doc = json.loads(data.decode("utf-8"))
    assert doc == JSON_ROWS
    assert [list(row) for row in doc] == [HEADER_NAMES] * 3  # exactly the CSV fields, in the CSV order


def test_fra_cli_10_json_exporter_is_an_export_port_with_the_gui_refusals(tmp_path: Path) -> None:
    from fra.export import JsonExporter

    ex = JsonExporter(_store())
    assert isinstance(ex, ExportPort)
    keep = tmp_path / "keep.json"
    keep.write_bytes(b"old")
    assert ex.export(ExportRequest(path=str(keep))).result is ExportOutcome.refusedFileExists
    assert keep.read_bytes() == b"old"
    assert ex.export(ExportRequest(path=str(keep), overwriteConfirmed=True)).result is ExportOutcome.exported
    assert json.loads(keep.read_text(encoding="utf-8")) == JSON_ROWS
    bad = ExportRequest(path=str(tmp_path / "no_dir" / "r.json"), overwriteConfirmed=True)
    assert ex.export(bad).result is ExportOutcome.refusedPathInvalid
    empty = JsonExporter(_store([]))
    assert empty.export(ExportRequest(path=str(tmp_path / "e.json"))).result is ExportOutcome.refusedNoPoints
    assert not (tmp_path / "e.json").exists()


def test_fra_cli_10_json_exporter_write_failure_is_refused_write_failed(tmp_path: Path) -> None:
    from fra.export import JsonExporter

    def boom(path: str, data: bytes) -> None:
        raise OSError("disk full")

    reply = JsonExporter(_store(), writer=boom).export(ExportRequest(path=str(tmp_path / "r.json")))
    assert reply.result is ExportOutcome.refusedWriteFailed


# --- FRA-CLI-10: exportResults through the CLI -----------------------------------------------------------
def test_fra_cli_10_the_csv_file_still_equals_the_golden_file_with_and_without_the_format_option(tmp_path: Path) -> None:
    for fmt in (None, "csv"):
        out = tmp_path / f"r_{fmt}.csv"
        run = _export(tmp_path, fmt, _store(), out)
        assert run.rc == exit_code(CliExitCode.success), run.out + run.err
        assert out.read_bytes() == GOLDEN_CSV


def test_fra_cli_10_the_json_file_holds_every_stored_point_including_the_invalid_one(tmp_path: Path) -> None:
    out = tmp_path / "r.json"
    run = _export(tmp_path, "json", _store(), out)
    assert run.rc == exit_code(CliExitCode.success), run.out + run.err
    doc = run.result()
    assert doc["command"] == "exportResults" and doc["ok"] is True and doc["pointCount"] == 3
    assert json.loads(out.read_text(encoding="utf-8")) == JSON_ROWS


def test_fra_cli_10_the_json_fields_and_values_are_exactly_the_csv_cells(tmp_path: Path) -> None:
    st = _store()
    csv_out, json_out = tmp_path / "r.csv", tmp_path / "r.json"
    assert _export(tmp_path, "csv", st, csv_out).rc == exit_code(CliExitCode.success)
    assert _export(tmp_path, "json", st, json_out).rc == exit_code(CliExitCode.success)
    rows = list(csv.reader(io.StringIO(csv_out.read_text(encoding="utf-8"), newline="")))
    names, cells = rows[0], rows[1:]
    doc = json.loads(json_out.read_text(encoding="utf-8"))
    assert len(doc) == len(cells) == 3
    for row, cell in zip(doc, cells, strict=True):
        assert list(row) == names
        for name, text in zip(names, cell, strict=True):
            value = row[name]
            if text == "":
                assert value is None, name  # an empty CSV cell is JSON null (PROVISIONAL)
            elif text in ("true", "false"):
                assert value is (text == "true"), name
            else:
                assert value == float(text), name


def test_fra_cli_10_an_existing_json_file_gives_the_gui_outcome_and_is_kept_until_overwrite(tmp_path: Path) -> None:
    out = tmp_path / "r.json"
    out.write_text("old", encoding="utf-8")
    first = _export(tmp_path, "json", _store(), out)
    doc = first.result()
    assert doc["ok"] is False and ExportOutcome.refusedFileExists.value in str(doc["detail"])
    assert first.rc == doc["exitCode"] != exit_code(CliExitCode.success)
    assert out.read_text(encoding="utf-8") == "old"
    second = _export(tmp_path, "json", _store(), out, "overwrite")
    assert second.rc == exit_code(CliExitCode.success)
    assert json.loads(out.read_text(encoding="utf-8")) == JSON_ROWS


def test_fra_cli_10_an_empty_store_gives_refused_no_points_for_json_and_writes_nothing(tmp_path: Path) -> None:
    out = tmp_path / "r.json"
    run = _export(tmp_path, "json", _store([]), out)
    doc = run.result()
    assert doc["ok"] is False and ExportOutcome.refusedNoPoints.value in str(doc["detail"])
    assert run.rc == doc["exitCode"] != exit_code(CliExitCode.success)
    assert not out.exists()


def test_fra_cli_10_every_json_refusal_is_reported_by_name_as_for_csv(tmp_path: Path) -> None:
    for outcome in ExportOutcome:
        if outcome is ExportOutcome.exported:
            continue
        run = _export(tmp_path, "json", _store(), tmp_path / "x.json", json_exporter=RecordingExporter(outcome))
        doc = run.result()
        assert doc["ok"] is False and outcome.value in str(doc["detail"]), outcome
        assert run.rc == doc["exitCode"] != exit_code(CliExitCode.success)


def test_fra_cli_10_each_format_uses_its_own_exporter_and_the_overwrite_switch_reaches_it(tmp_path: Path) -> None:
    csv_ex, json_ex = RecordingExporter(), RecordingExporter()
    _export(tmp_path, "json", _store(), tmp_path / "a.json", "overwrite", exporter=csv_ex, json_exporter=json_ex)
    assert csv_ex.requests == [] and len(json_ex.requests) == 1
    assert json_ex.requests[0].path == str(tmp_path / "a.json") and json_ex.requests[0].overwriteConfirmed is True
    csv_ex2, json_ex2 = RecordingExporter(), RecordingExporter()
    _export(tmp_path, "csv", _store(), tmp_path / "a.csv", exporter=csv_ex2, json_exporter=json_ex2)
    assert len(csv_ex2.requests) == 1 and json_ex2.requests == []


def test_fra_cli_10_an_unknown_export_format_is_a_usage_error_and_exports_nothing(tmp_path: Path) -> None:
    out = tmp_path / "r.xml"
    run = _export(tmp_path, "xml", _store(), out)
    assert run.rc == exit_code(CliExitCode.usageError)
    assert not out.exists()


# --- FRA-CLI-07: the stop wait is the command timeout plus the off command's timeout -----------------------
CMD_TIMEOUT = 0.5  # commandTimeout; PROVISIONAL: the off command's own timeout equals it (module doc)
SLACK = 0.9  # s, scheduling and shutdown allowance on a loaded host


class _DeafFacade(FakeFacade):
    """A worker that takes the sweep start but never answers requestStop with a settled state (the off path
    is slow), so only the CLI's own wait bound ends the stop wait."""

    def post_command(self, cmd: Any) -> None:
        if isinstance(cmd, SweepCommand) and cmd.code is SweepCommandCode.requestStop:
            self.calls.append("post_command")
            self.posted.append(cmd)
            return
        super().post_command(cmd)


def _stop_run(tmp_path: Path, facade: FakeFacade) -> tuple[Any, float]:
    ev = threading.Event()
    stamp: list[float] = []

    def stop_when_sweeping(f: FakeFacade) -> None:  # the stop request arrives while the sweep runs
        if f.sweeping and not ev.is_set():
            stamp.append(time.monotonic())
            f.stop_at = stamp[0]  # type: ignore[attr-defined]
            ev.set()

    prior = facade.on_drain
    facade.on_drain = lambda f: (prior(f) if prior else None, stop_when_sweeping(f))[0]
    run = run_cli(argv(CliCommand.sweep, settingsFile=write_settings(tmp_path / "s.json", commandTimeout=CMD_TIMEOUT)),
                  facade=facade, stop_event=ev)
    assert stamp, "the sweep never started, so no stop was requested"
    return run, time.monotonic() - stamp[0]


def test_fra_cli_07_the_stop_wait_lasts_the_command_timeout_plus_the_off_command_timeout(tmp_path: Path) -> None:
    facade = _DeafFacade()  # never reports a settled state after the stop
    run, took = _stop_run(tmp_path, facade)
    assert facade.codes().count(SweepCommandCode.requestStop) == 1
    assert took >= 2 * CMD_TIMEOUT * 0.95, f"gave up after {took:.2f} s, before commandTimeout + off timeout"
    assert took < 2 * CMD_TIMEOUT + SLACK
    assert run.rc in (exit_code(CliExitCode.aborted), exit_code(CliExitCode.safeStopFailed))


def test_fra_cli_07_a_safe_stop_failure_reported_inside_the_bound_ends_with_safe_stop_failed(tmp_path: Path) -> None:
    facade = _DeafFacade()

    def late_unknown(f: FakeFacade) -> None:  # after commandTimeout, inside commandTimeout + off timeout
        at = getattr(f, "stop_at", None)
        if at is not None and time.monotonic() - at > 1.4 * CMD_TIMEOUT and not getattr(f, "_sent", False):
            f._sent = True  # type: ignore[attr-defined]
            f.push(SweepStatus(stateName=SweepStateName.failed, outputStateUnknown=True))

    facade.on_drain = late_unknown
    run, took = _stop_run(tmp_path, facade)
    assert run.rc == run.result()["exitCode"] == exit_code(CliExitCode.safeStopFailed)
    assert run.result()["outputStateUnknown"] is True
    assert took < 2 * CMD_TIMEOUT + SLACK


# --- FRA-CLI-04 / FRA-CLI-05: identify that hits a link failure event --------------------------------------
class _FailingConnectFacade(FakeFacade):
    """The link reports a failed event instead of connected (the instrument is unreachable)."""

    def _connect(self) -> None:
        self._status.append(LinkEvent(kind=LinkEventKind.failed, detail="no route to host"))


def test_fra_cli_05_an_identify_that_hits_a_link_failure_event_ends_with_connection_failure(tmp_path: Path) -> None:
    # The desk requires the exit code (use case step 1: "exit code success, or connectionFailure"; FRA-CLI-05 a
    # distinct code for connection failure, repeated in CliResult.exitCode). It does NOT require the event text in
    # CliResult.detail (detail is free text), so the text is not asserted here.
    run = run_cli(argv(CliCommand.identify, settingsFile=write_settings(tmp_path / "s.json")),
                  facade=_FailingConnectFacade())
    doc = run.result()
    assert doc["command"] == "identify" and doc["ok"] is False
    assert run.rc == doc["exitCode"] == exit_code(CliExitCode.connectionFailure)
    assert set(doc) >= {"command", "ok", "exitCode"} and "MAKER" not in str(doc.get("detail"))
