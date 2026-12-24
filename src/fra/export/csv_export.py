"""CSV export (FRA-EXP-01..04): the CsvFile layout and the CsvExporter ExportPort.

Layout (FRA-EXP-02, -03): header ``frequency_Hz,gain_dB,phase_deg,vin_V,vout_V,clipped,valid``,
comma delimiter, point decimal mark, UTF-8 without BOM, CRLF after every line.
Spelling of values (provisional, the desk does not pin it): floats as ``repr(float)``,
booleans as ``true``/``false``; an invalid point has empty gain and phase cells.
Stdlib only; the file write goes through an injectable writer seam.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from fra.contracts import (
    ExportOutcome,
    ExportReply,
    ExportRequest,
    MeasurementPoint,
)

HEADER = "frequency_Hz,gain_dB,phase_deg,vin_V,vout_V,clipped,valid"

Writer = Callable[[str, bytes], None]


class SnapshotSource(Protocol):
    def snapshot(self) -> list[MeasurementPoint]:
        ...


def _num(value: float) -> str:
    return repr(float(value))


def _flag(value: bool) -> str:
    return "true" if value else "false"


def field_names() -> tuple[str, ...]:
    """The CsvFile column names, in order (shared with the JSON export)."""
    return tuple(HEADER.split(","))


def csv_bytes(points: Sequence[MeasurementPoint]) -> bytes:
    """The whole CSV file for the points, in the given order."""
    lines = [HEADER]
    for p in points:
        gain, phase = (_num(p.gainDb), _num(p.phaseDeg)) if p.valid else ("", "")
        cells = [_num(p.frequency), gain, phase, _num(p.vinAmpl), _num(p.voutAmpl),
                 _flag(p.clipped), _flag(p.valid)]
        lines.append(",".join(cells))
    return "".join(line + "\r\n" for line in lines).encode("utf-8")


def _write_bytes(path: str, data: bytes) -> None:
    # Binary mode: no newline translation on any OS.
    Path(path).write_bytes(data)


def _path_invalid(path: str) -> bool:
    if not path:
        return True
    target = Path(path)
    return target.is_dir() or not target.parent.is_dir()


class CsvExporter:
    """Implements ExportPort: writes the source's current points to a CSV file."""

    def __init__(self, source: SnapshotSource, *, writer: Writer | None = None) -> None:
        self._source = source
        self._writer: Writer = writer if writer is not None else _write_bytes

    def export(self, request: ExportRequest) -> ExportReply:
        points = self._source.snapshot()
        if not points:
            return ExportReply(result=ExportOutcome.refusedNoPoints)
        if _path_invalid(request.path):
            return ExportReply(result=ExportOutcome.refusedPathInvalid)
        if Path(request.path).exists() and not request.overwriteConfirmed:
            return ExportReply(result=ExportOutcome.refusedFileExists)
        try:
            self._writer(request.path, csv_bytes(points))
        except OSError:
            return ExportReply(result=ExportOutcome.refusedWriteFailed)
        return ExportReply(result=ExportOutcome.exported)
