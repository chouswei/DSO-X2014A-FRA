"""Sampling plan (FRA-ACQ-09): fs and record length so that cycles >= N and points per cycle >= P."""
from __future__ import annotations

from dataclasses import dataclass

# Record lengths of the NORMal points mode (desk DsoX2014AScope constraint normalPoints).
NORMAL_POINTS = (100, 250, 500, 1000)
_EPS = 1e-12


@dataclass(frozen=True, kw_only=True)
class SamplingPlan:
    nSamples: int
    fs: float


def plan_sampling(
    frequency: float,
    *,
    min_cycles: int | None,
    min_points_per_cycle: int | None,
    sample_rate_max: float | None,
    memory_depth: int | None,
) -> SamplingPlan | None:
    """The smallest record that meets the rule, at the lowest fs that meets it; None if none fits.

    Any unset limit gives None (no default). cycles = n*f/fs >= N and fs/f >= P.
    """
    if min_cycles is None or min_points_per_cycle is None or sample_rate_max is None or memory_depth is None:
        return None
    if frequency <= 0.0:
        return None
    fs_floor = min_points_per_cycle * frequency
    for n in NORMAL_POINTS:
        if n > memory_depth:
            break
        # n*f/fs >= N  <=>  fs <= n*f/N ; fs >= P*f. The plan sits at the upper end (most points
        # per cycle) of the allowed band, capped by the sample rate.
        fs_ceiling = min(n * frequency / min_cycles, sample_rate_max)
        if fs_ceiling >= fs_floor * (1.0 - _EPS):
            return SamplingPlan(nSamples=n, fs=max(fs_ceiling, fs_floor))
    return None
