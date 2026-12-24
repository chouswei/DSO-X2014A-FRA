"""The sweep frequency list (FRA-SWP-12): logarithmic spacing from start, stop appended once."""

from __future__ import annotations

import math

# Two frequencies within this relative distance are the same point (the stop on the grid).
_SAME_POINT_REL = 1e-9


def _finite_number(name: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return float(value)


def sweep_frequencies(start: float, stop: float, points_per_decade: int) -> list[float]:
    """f_i = start * 10**(i / ppd) for i < N, N = floor(ppd * log10(stop / start)) + 1; the stop
    is appended when the last grid point lies below it, and taken as the stop when it is on it."""
    f0 = _finite_number("startFrequency", start)
    f1 = _finite_number("stopFrequency", stop)
    if isinstance(points_per_decade, bool) or not isinstance(points_per_decade, int):
        raise ValueError("pointsPerDecade must be an integer")
    if f0 <= 0:
        raise ValueError("startFrequency must be above zero")
    if f1 < f0:
        raise ValueError("startBelowStop: stopFrequency must not be below startFrequency")
    if points_per_decade < 1:
        raise ValueError("countsAtLeastOne: pointsPerDecade must be at least 1")
    if f0 == f1:
        return [f0]
    n = math.floor(points_per_decade * math.log10(f1 / f0)) + 1
    freqs = [f0] + [f0 * 10 ** (i / points_per_decade) for i in range(1, n)]
    if math.isclose(freqs[-1], f1, rel_tol=_SAME_POINT_REL):
        freqs[-1] = f1
    elif freqs[-1] < f1:
        freqs.append(f1)
    return freqs
