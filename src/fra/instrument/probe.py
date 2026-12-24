"""Probe ratio to attenuation factor (FRA-ACQ-10, -11)."""
from __future__ import annotations

from fra.contracts import ProbeRatio

_FACTORS = {ProbeRatio.x1: 1.0, ProbeRatio.x10: 10.0}


def probe_factor(ratio: ProbeRatio | None) -> float:
    """x1 -> 1.0, x10 -> 10.0; an absent ratio is x1 (FRA-ACQ-11)."""
    if ratio is None:
        return 1.0
    return _FACTORS[ratio]
