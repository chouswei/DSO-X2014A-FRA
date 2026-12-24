"""Device-under-test models for the simulator: the voltage transfer ch2/ch1 at a frequency."""
from __future__ import annotations

import cmath
import math
from collections.abc import Callable
from typing import Protocol

Curve = float | Callable[[float], float]


class Dut(Protocol):
    def response(self, f_hz: float) -> complex:
        """Voltage transfer (CH2 over CH1) at f_hz, as a complex number."""
        ...


def _at(curve: Curve, f_hz: float) -> float:
    return float(curve(f_hz)) if callable(curve) else float(curve)


class RcDut:
    """First-order RC low pass: H = 1 / (1 + j 2 pi f R C)."""

    def __init__(self, r: float = 1000.0, c: float = 100e-9) -> None:
        self.r = r
        self.c = c

    def response(self, f_hz: float) -> complex:
        return 1.0 / complex(1.0, 2.0 * math.pi * f_hz * self.r * self.c)


class ThroughDut:
    """A wire: gain 1, phase 0."""

    def response(self, f_hz: float) -> complex:
        return complex(1.0, 0.0)


class LinearDut:
    """Constant gain (dB) and phase (degrees), or functions of frequency in Hz."""

    def __init__(self, gain_db: Curve = 0.0, phase_deg: Curve = 0.0) -> None:
        self.gain_db = gain_db
        self.phase_deg = phase_deg

    def response(self, f_hz: float) -> complex:
        gain = 10.0 ** (_at(self.gain_db, f_hz) / 20.0)
        return cmath.rect(gain, math.radians(_at(self.phase_deg, f_hz)))
