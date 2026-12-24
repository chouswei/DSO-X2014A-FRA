"""Sine fit, gain in dB, phase wrapping and phasor averaging (FRA-ANA-01, -02, -05).

Sine model: ``x(t) = offset + amplitude * cos(2*pi*f*t + phase)``, ``t = k * sampleInterval``.
Pure Python (stdlib only).
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from fra.contracts.items import WaveformRecord

_WRAP_EPS_DEG = 1e-9


@dataclass(frozen=True, kw_only=True)
class SineFit:
    """Result of a least-squares sine fit. ``amplitude`` is the peak amplitude."""

    amplitude: float
    phaseDeg: float
    offset: float
    residual: float

    @property
    def phasor(self) -> complex:
        return self.amplitude * complex(math.cos(math.radians(self.phaseDeg)),
                                        math.sin(math.radians(self.phaseDeg)))


def wrap_phase_deg(phase_deg: float) -> float:
    """Wrap an angle in degrees to (-180, 180]. -180 becomes +180."""
    wrapped = (phase_deg + 180.0) % 360.0 - 180.0
    if wrapped <= -180.0 + _WRAP_EPS_DEG:
        return 180.0
    return wrapped


def _solve3(m: list[list[float]], v: list[float]) -> list[float]:
    """Solve a 3x3 linear system by Gaussian elimination with partial pivoting."""
    a = [row[:] + [v[i]] for i, row in enumerate(m)]
    for col in range(3):
        pivot = max(range(col, 3), key=lambda r: abs(a[r][col]))
        if a[pivot][col] == 0.0:
            raise ValueError("singular fit: the record does not determine a sine")
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(col + 1, 3):
            factor = a[r][col] / a[col][col]
            for c in range(col, 4):
                a[r][c] -= factor * a[col][c]
    x = [0.0, 0.0, 0.0]
    for r in range(2, -1, -1):
        s = a[r][3] - sum(a[r][c] * x[c] for c in range(r + 1, 3))
        x[r] = s / a[r][r]
    return x


def fit_sine(record: WaveformRecord, frequency: float | None = None) -> SineFit:
    """Least-squares fit of offset + a*cos + b*sin at a known frequency (FRA-ANA-01).

    The frequency is ``record.actualFrequency`` when set, else ``frequency``.
    """
    f = record.actualFrequency if record.actualFrequency is not None else frequency
    if f is None:
        raise ValueError("no frequency: record.actualFrequency and frequency are both unset")
    dt = record.sampleInterval
    if dt is None or dt <= 0.0:
        raise ValueError("sampleInterval must be set and positive")
    samples = record.samples
    n = len(samples)
    if n < 4:
        raise ValueError("a sine fit needs at least 4 samples")

    w = 2.0 * math.pi * f
    basis = [(math.cos(w * k * dt), math.sin(w * k * dt)) for k in range(n)]

    # normal equations for the columns (cos, sin, 1)
    m = [[0.0] * 3 for _ in range(3)]
    v = [0.0, 0.0, 0.0]
    for (c, s), y in zip(basis, samples):
        row = (c, s, 1.0)
        for i in range(3):
            v[i] += row[i] * y
            for j in range(3):
                m[i][j] += row[i] * row[j]
    a, b, offset = _solve3(m, v)

    amplitude = math.hypot(a, b)
    # a = A cos(phase), b = -A sin(phase)
    phase_deg = wrap_phase_deg(math.degrees(math.atan2(-b, a)))

    sum_sq = 0.0
    for (c, s), y in zip(basis, samples):
        err = y - (offset + a * c + b * s)
        sum_sq += err * err
    rms = math.sqrt(sum_sq / n)
    residual = rms / amplitude if amplitude > 0.0 else math.inf
    return SineFit(amplitude=amplitude, phaseDeg=phase_deg, offset=offset, residual=residual)


def gain_db(out_amplitude: float, in_amplitude: float) -> float:
    """20*log10(out/in). NaN (never an exception) when either amplitude is <= 0 (FRA-ANA-02)."""
    if out_amplitude <= 0.0 or in_amplitude <= 0.0:
        return math.nan
    return 20.0 * math.log10(out_amplitude / in_amplitude)


def average_phasors(phasors: Iterable[complex]) -> complex:
    """Arithmetic mean of complex phasors. Never averages gain or phase (FRA-ANA-05)."""
    items = list(phasors)
    if not items:
        raise ValueError("cannot average an empty set of phasors")
    return sum(items, 0j) / len(items)
