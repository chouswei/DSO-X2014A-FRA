"""Plot data for the Bode view (FRA-UI-02, FRA-SYS-02). Qt-free."""
from __future__ import annotations

from collections.abc import Sequence

from fra.contracts import MeasurementPoint


def unwrap_phase(phases: Sequence[float]) -> list[float]:
    """Add multiples of 360 so that neighbours differ by at most 180 degrees. Display only."""
    out: list[float] = []
    offset = 0.0
    prev: float | None = None
    for ph in phases:
        if prev is not None:
            delta = ph - prev
            if delta > 180.0:
                offset -= 360.0 * ((delta + 180.0) // 360.0)
            elif delta < -180.0:
                offset += 360.0 * ((-delta + 180.0) // 360.0)
        out.append(ph + offset)
        prev = ph
    return out


class PlotData:
    """Frequency (Hz, the requested frequency), gain (dB) and unwrapped display phase (degrees) of the points
    drawn so far. Invalid points are not added; clipped points are listed for a warning mark."""

    def __init__(self) -> None:
        self.frequencies: list[float] = []
        self.gain_db: list[float] = []
        self.phase_deg: list[float] = []
        self.clipped_frequencies: list[float] = []
        self._wrapped: list[float] = []

    def add_point(self, point: MeasurementPoint) -> None:
        if not point.valid:
            return
        self._wrapped.append(point.phaseDeg)
        self.frequencies.append(point.frequency)
        self.gain_db.append(point.gainDb)
        self.phase_deg = unwrap_phase(self._wrapped)
        if point.clipped:
            self.clipped_frequencies.append(point.frequency)

    def clear(self) -> None:
        self.frequencies.clear()
        self.gain_db.clear()
        self.phase_deg = []
        self.clipped_frequencies.clear()
        self._wrapped.clear()
