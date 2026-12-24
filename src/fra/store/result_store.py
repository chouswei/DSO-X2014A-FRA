"""Result store (FRA-EXP-06): the arrival-ordered points of the current sweep.

Implements the PointPort the sweep engine calls. Stdlib only; no I/O.
"""
from __future__ import annotations

import threading

from fra.contracts import MeasurementPoint


class ResultStore:
    """Thread-safe list of the measurement points of one sweep, in arrival order."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._points: list[MeasurementPoint] = []

    def on_point(self, point: MeasurementPoint) -> None:
        with self._lock:
            self._points.append(point)

    def clear(self) -> None:
        with self._lock:
            self._points.clear()

    def snapshot(self) -> list[MeasurementPoint]:
        """A new list of the stored points; later ingest or clear does not change it."""
        with self._lock:
            return list(self._points)

    def __len__(self) -> int:
        with self._lock:
            return len(self._points)
