"""Red-first checks for the CSV exporter (FRA-EXP-01, -02, -03, -04).

PUBLIC API THE PERFORMER MUST IMPLEMENT
=======================================
module ``fra.export`` (package ``src/fra/export/``) exports:

* ``csv_bytes(points: Sequence[MeasurementPoint]) -> bytes``
      The whole file as bytes, layout of the data item CsvLayout (FRA-EXP-03):
      header row ``frequency_Hz,gain_dB,phase_deg,vin_V,vout_V,clipped,valid``; one row per point in the
      given order, columns frequency, gainDb, phaseDeg, vinAmpl, voutAmpl, clipped, valid (FRA-EXP-02);
      comma delimiter, point decimal mark, UTF-8 without BOM, every line (the last too) ends CRLF.
      PROVISIONAL spelling (the desk does not pin it): a float is written with ``repr(float(x))``
      (``100.0``, ``0.0001``, ``-45.0``), clipped and valid as ``true`` / ``false``; an invalid point
      (valid False) has EMPTY cells for gain_dB and phase_deg and still writes the other columns.
      The column ``frequency_Hz`` is ``frequency`` (the requested one), not ``actualFrequency``.
* ``CsvExporter(source, *, writer=None)``  implements ``fra.contracts.ExportPort``.
      ``source`` is any object with ``snapshot() -> list[MeasurementPoint]`` (the ResultStore).
      ``export(ExportRequest) -> ExportReply`` takes ``source.snapshot()`` and writes ``csv_bytes``.
      ``writer(path: str, data: bytes) -> None`` is the file-write seam (default: write the bytes
      as is, binary, so no newline translation on any OS); an ``OSError`` from it gives
      refusedWriteFailed.
      Refusals, one ExportOutcome each, nothing written (an existing file is left untouched):
        refusedNoPoints      snapshot is empty
        refusedPathInvalid   path is empty, its parent directory does not exist, or it is a directory
        refusedFileExists    the file exists and ``overwriteConfirmed`` is False
        refusedWriteFailed   the writer raised OSError
      Success: ``ExportOutcome.exported``; an existing file is replaced only with overwriteConfirmed.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from fra.contracts import (
    ExportOutcome,
    ExportPort,
    ExportReply,
    ExportRequest,
    MeasurementPoint,
)

NAN = float("nan")

HEADER = b"frequency_Hz,gain_dB,phase_deg,vin_V,vout_V,clipped,valid\r\n"

GOLDEN = (
    HEADER
    + b"100.0,-0.0432137,-3.5762,0.5,0.4975,false,true\r\n"
    + b"1591.5,-3.0103,-45.0,0.5,0.3535,false,true\r\n"
    + b"1000000.0,,,0.0001,0.0,true,false\r\n"
)


def _points() -> list[MeasurementPoint]:
    return [
        MeasurementPoint(frequency=100.0, gainDb=-0.0432137, phaseDeg=-3.5762, vinAmpl=0.5,
                         voutAmpl=0.4975, actualFrequency=100.5),
        MeasurementPoint(frequency=1591.5, gainDb=-3.0103, phaseDeg=-45.0, vinAmpl=0.5, voutAmpl=0.3535),
        MeasurementPoint(frequency=1_000_000.0, gainDb=NAN, phaseDeg=NAN, vinAmpl=0.0001, voutAmpl=0.0,
                         clipped=True, valid=False),
    ]


class _Source:
    def __init__(self, points: list[MeasurementPoint]) -> None:
        self._points = points

    def snapshot(self) -> list[MeasurementPoint]:
        return list(self._points)


def _exporter(points: list[MeasurementPoint] | None = None, **kw):
    from fra.export import CsvExporter

    return CsvExporter(_Source(_points() if points is None else points), **kw)


def _req(path: Path, overwrite: bool = False) -> ExportRequest:
    return ExportRequest(path=str(path), overwriteConfirmed=overwrite)


# ---- FRA-EXP-01 CsvFile -------------------------------------------------------------------------

def test_fra_exp_01_exporter_is_an_export_port():
    assert isinstance(_exporter(), ExportPort)


def test_fra_exp_01_file_holds_one_row_per_stored_point(tmp_path):
    out = tmp_path / "r.csv"
    reply = _exporter().export(_req(out))
    assert isinstance(reply, ExportReply)
    assert reply.result is ExportOutcome.exported
    lines = out.read_bytes().split(b"\r\n")
    assert len(lines) == 1 + 3 + 1  # header, three points, empty tail after the last CRLF
    assert lines[-1] == b""


def test_fra_exp_01_partial_store_export_works(tmp_path):
    out = tmp_path / "partial.csv"
    one = _points()[:1]
    assert _exporter(one).export(_req(out)).result is ExportOutcome.exported
    assert out.read_bytes() == HEADER + b"100.0,-0.0432137,-3.5762,0.5,0.4975,false,true\r\n"


# ---- FRA-EXP-02 CsvColumns ----------------------------------------------------------------------

def test_fra_exp_02_columns_in_the_fixed_order():
    from fra.export import csv_bytes

    p = MeasurementPoint(frequency=1.0, gainDb=2.0, phaseDeg=3.0, vinAmpl=4.0, voutAmpl=5.0,
                         clipped=True, valid=True)
    rows = csv_bytes([p]).decode("utf-8").split("\r\n")
    assert rows[0] == "frequency_Hz,gain_dB,phase_deg,vin_V,vout_V,clipped,valid"
    assert rows[1] == "1.0,2.0,3.0,4.0,5.0,true,true"


def test_fra_exp_02_frequency_column_is_the_requested_frequency():
    from fra.export import csv_bytes

    p = MeasurementPoint(frequency=100.0, gainDb=0.0, phaseDeg=0.0, vinAmpl=1.0, voutAmpl=1.0,
                         actualFrequency=100.5)
    assert csv_bytes([p]).decode().split("\r\n")[1].startswith("100.0,")


# ---- FRA-EXP-03 CsvLayoutFixed ------------------------------------------------------------------

def test_fra_exp_03_golden_bytes_of_the_whole_layout():
    from fra.export import csv_bytes

    assert csv_bytes(_points()) == GOLDEN


def test_fra_exp_03_golden_file_written_byte_for_byte(tmp_path):
    out = tmp_path / "golden.csv"
    assert _exporter().export(_req(out)).result is ExportOutcome.exported
    data = out.read_bytes()
    assert data == GOLDEN  # no newline translation, whatever the OS
    assert not data.startswith(b"\xef\xbb\xbf")  # UTF-8 without BOM
    assert b"\n" not in data.replace(b"\r\n", b"")  # CRLF only


def test_fra_exp_03_invalid_point_has_empty_gain_and_phase_cells():
    from fra.export import csv_bytes

    inv = MeasurementPoint(frequency=5.0, gainDb=NAN, phaseDeg=NAN, vinAmpl=0.25, voutAmpl=0.0,
                           valid=False)
    row = csv_bytes([inv]).decode().split("\r\n")[1]
    assert row == "5.0,,,0.25,0.0,false,false"


def test_fra_exp_03_point_decimal_mark_and_comma_delimiter():
    from fra.export import csv_bytes

    p = MeasurementPoint(frequency=1234.5, gainDb=-1.5, phaseDeg=-2.5, vinAmpl=0.5, voutAmpl=0.25)
    row = csv_bytes([p]).decode().split("\r\n")[1]
    assert row.split(",") == ["1234.5", "-1.5", "-2.5", "0.5", "0.25", "false", "true"]


# ---- FRA-EXP-04 CsvRefusals ---------------------------------------------------------------------

def test_fra_exp_04_no_points_is_refused_and_writes_nothing(tmp_path):
    out = tmp_path / "none.csv"
    assert _exporter([]).export(_req(out)).result is ExportOutcome.refusedNoPoints
    assert not out.exists()


@pytest.mark.parametrize("kind", ["empty", "missing_parent", "directory"])
def test_fra_exp_04_path_invalid_is_refused(tmp_path, kind):
    path = {"empty": "", "missing_parent": str(tmp_path / "no_such_dir" / "r.csv"),
            "directory": str(tmp_path)}[kind]
    reply = _exporter().export(ExportRequest(path=path, overwriteConfirmed=True))
    assert reply.result is ExportOutcome.refusedPathInvalid
    assert not (tmp_path / "no_such_dir").exists()


def test_fra_exp_04_write_failed_is_refused(tmp_path):
    def boom(path: str, data: bytes) -> None:
        raise OSError("disk full")

    assert _exporter(writer=boom).export(_req(tmp_path / "r.csv")).result is ExportOutcome.refusedWriteFailed


def test_fra_exp_04_existing_file_is_not_overwritten_without_confirmation(tmp_path):
    out = tmp_path / "keep.csv"
    out.write_bytes(b"old")
    assert _exporter().export(_req(out)).result is ExportOutcome.refusedFileExists
    assert out.read_bytes() == b"old"


def test_fra_exp_04_existing_file_is_replaced_when_confirmed(tmp_path):
    out = tmp_path / "keep.csv"
    out.write_bytes(b"old")
    assert _exporter().export(_req(out, overwrite=True)).result is ExportOutcome.exported
    assert out.read_bytes() == GOLDEN
