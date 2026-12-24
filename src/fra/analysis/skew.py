"""Channel skew correction (FRA-ANA-08): exact table match, no interpolation."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from fra.analysis.sine import wrap_phase_deg
from fra.contracts.items import SkewCorrection


@dataclass(frozen=True, kw_only=True)
class CorrectedResult:
    gainDb: float
    phaseDeg: float
    corrected: bool


def apply_channel_correction(
    gain_db: float,
    phase_deg: float,
    f: float,
    table: Sequence[SkewCorrection],
) -> CorrectedResult:
    """Subtract the stored entry at exactly frequency ``f``; otherwise return raw, flagged uncorrected."""
    for entry in table:
        if math.isclose(entry.frequency, f, rel_tol=1e-9):
            return CorrectedResult(
                gainDb=gain_db - entry.gainDb,
                phaseDeg=wrap_phase_deg(phase_deg - entry.phaseDeg),
                corrected=True,
            )
    return CorrectedResult(gainDb=gain_db, phaseDeg=wrap_phase_deg(phase_deg), corrected=False)
