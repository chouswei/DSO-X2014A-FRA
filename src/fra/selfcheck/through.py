"""Through-connection reference check (FRA-CHK-05).

A pure function over the points of a through run (CH1 and CH2 on the same node). The corrections
are the readings themselves, unchanged, in input order, whatever the result is; they have the
shape of the settings skew table.
Stdlib only; does not import fra.analysis.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from fra.contracts import MeasurementPoint, SelfCheckResult, SkewCorrection


@dataclass(frozen=True, kw_only=True)
class ThroughReferenceResult:
    result: SelfCheckResult
    corrections: list[SkewCorrection]


def check_through(
    points: Sequence[MeasurementPoint],
    *,
    tolerance_db: float | None,
    tolerance_phase_deg: float | None,
) -> ThroughReferenceResult:
    corrections = [
        SkewCorrection(frequency=p.frequency, gainDb=p.gainDb, phaseDeg=p.phaseDeg) for p in points
    ]
    if tolerance_db is None or tolerance_phase_deg is None or not points:
        result = SelfCheckResult["notChecked"]
    elif all(p.valid and abs(p.gainDb) <= tolerance_db and abs(p.phaseDeg) <= tolerance_phase_deg
             for p in points):
        result = SelfCheckResult["pass"]
    else:
        result = SelfCheckResult["fail"]
    return ThroughReferenceResult(result=result, corrections=corrections)
