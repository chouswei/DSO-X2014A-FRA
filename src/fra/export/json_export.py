"""JSON export (FRA-CLI-10): the same points and fields as the CSV, as one JSON array.

PROVISIONAL shape (the desk does not pin it): UTF-8 without BOM, one array, one object per point in
store order, keys exactly the CSV column names in CSV order, numbers as JSON numbers, ``clipped`` and
``valid`` as booleans, an invalid point has null ``gain_dB`` and ``phase_deg``. Stdlib only.
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from fra.contracts import ExportOutcome, ExportReply, ExportRequest, MeasurementPoint

from .csv_export import SnapshotSource, Writer, _path_invalid, _write_bytes, field_names


def json_bytes(points: Sequence[MeasurementPoint]) -> bytes:
    """The whole JSON file for the points, in the given order."""
    names = field_names()
    rows = []
    for p in points:
        gain, phase = (float(p.gainDb), float(p.phaseDeg)) if p.valid else (None, None)
        values = [float(p.frequency), gain, phase, float(p.vinAmpl), float(p.voutAmpl), p.clipped, p.valid]
        rows.append(dict(zip(names, values, strict=True)))
    return json.dumps(rows, allow_nan=False).encode("utf-8")


class JsonExporter:
    """Implements ExportPort: writes the source's current points to a JSON file."""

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
            self._writer(request.path, json_bytes(points))
        except OSError:
            return ExportReply(result=ExportOutcome.refusedWriteFailed)
        return ExportReply(result=ExportOutcome.exported)
