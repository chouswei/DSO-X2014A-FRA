"""RC self-check (FRA-CHK-01, -02, -04): compare measured points with the ideal RC low-pass.

Uses the measured R and C from the settings (never the nominal values). Any unset tolerance or
measured value, or no points, gives notChecked: there is no fallback value.
Stdlib only; does not import fra.analysis.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Protocol

from fra.contracts import MeasurementPoint, SelfCheckResult
from fra.settings import Settings


class SnapshotSource(Protocol):
    def snapshot(self) -> list[MeasurementPoint]:
        ...


def rc_corner_frequency(r_ohm: float, c_farad: float) -> float:
    """fc = 1 / (2 pi R C), in Hz."""
    return 1.0 / (2.0 * math.pi * r_ohm * c_farad)


def rc_expected_gain(f_hz: float, fc_hz: float) -> float:
    """Linear gain of the ideal low-pass: 1 / sqrt(1 + (f/fc)^2)."""
    return 1.0 / math.sqrt(1.0 + (f_hz / fc_hz) ** 2)


def rc_expected_phase(f_hz: float, fc_hz: float) -> float:
    """Phase of the ideal low-pass, in radians: -atan(f/fc)."""
    return -math.atan(f_hz / fc_hz)


class RcSelfCheck:
    """Checks measured points against the RC curve built from the measured R and C."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def check(self, points: Sequence[MeasurementPoint]) -> SelfCheckResult:
        s = self._settings
        if (s.measuredR is None or s.measuredC is None or s.selfCheckToleranceDb is None
                or s.selfCheckTolerancePhaseDeg is None or not points):
            return SelfCheckResult["notChecked"]
        fc = rc_corner_frequency(s.measuredR, s.measuredC)
        for p in points:
            if not p.valid:
                return SelfCheckResult["fail"]
            expected_db = 20.0 * math.log10(rc_expected_gain(p.frequency, fc))
            expected_deg = math.degrees(rc_expected_phase(p.frequency, fc))
            if (abs(p.gainDb - expected_db) > s.selfCheckToleranceDb
                    or abs(p.phaseDeg - expected_deg) > s.selfCheckTolerancePhaseDeg):
                return SelfCheckResult["fail"]
        return SelfCheckResult["pass"]

    def run(self, store: SnapshotSource) -> SelfCheckResult:
        """The same check on the store's snapshot."""
        return self.check(store.snapshot())
