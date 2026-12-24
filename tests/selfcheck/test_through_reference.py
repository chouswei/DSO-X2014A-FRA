"""Red-first checks for the through-connection reference check (FRA-CHK-05).

PUBLIC API THE PERFORMER MUST IMPLEMENT
=======================================
module ``fra.selfcheck`` (same package as the RC self-check) also exports:

* ``check_through(points, *, tolerance_db, tolerance_phase_deg) -> ThroughReferenceResult``
      A pure function over the points of a through run (CH1 and CH2 on the same node).
      ``tolerance_db`` and ``tolerance_phase_deg`` are ``float | None`` (the settings
      throughToleranceDb and throughTolerancePhaseDeg; unset = None, no default).
* ``ThroughReferenceResult``  frozen dataclass, keyword-only fields:
      ``result``       SelfCheckResult: ["pass"] when every point has |gainDb| <= tolerance_db and
                       |phaseDeg| <= tolerance_phase_deg (around 0 dB and 0 deg); ["fail"] when any point
                       is outside; ["notChecked"] when either tolerance is None or there are no points.
      ``corrections``  list[fra.contracts.SkewCorrection], one per input point in the input order, each
                       SkewCorrection(frequency=p.frequency, gainDb=p.gainDb, phaseDeg=p.phaseDeg):
                       the reading of that frequency, unchanged (exactly equal), whatever ``result`` is.
      The corrections have the shape of the settings skew table
      (``Settings.skewTable`` entries {frequency, gainDb, phaseDeg}; ``Settings.skew_corrections()``).
Imports nothing from fra.analysis.
"""
from __future__ import annotations

import dataclasses

import pytest

from fra.contracts import MeasurementPoint, SelfCheckResult, SkewCorrection
from fra.settings import Settings

PASS = SelfCheckResult["pass"]
FAIL = SelfCheckResult["fail"]
NOT = SelfCheckResult["notChecked"]

FREQS = [10.0, 100.0, 1_000.0, 10_000.0, 100_000.0, 1_000_000.0]


def _through(dg: float = 0.0, dp: float = 0.0) -> list[MeasurementPoint]:
    return [MeasurementPoint(frequency=f, gainDb=dg, phaseDeg=dp, vinAmpl=0.5, voutAmpl=0.5) for f in FREQS]


def _run(points, db=0.5, deg=2.0):
    from fra.selfcheck import check_through

    return check_through(points, tolerance_db=db, tolerance_phase_deg=deg)


def test_fra_chk_05_passes_on_ideal_zero_db_zero_degree_points():
    assert _run(_through()).result == PASS


def test_fra_chk_05_fails_on_a_one_db_offset_point():
    pts = _through()
    pts[3] = MeasurementPoint(frequency=pts[3].frequency, gainDb=1.0, phaseDeg=0.0, vinAmpl=0.5, voutAmpl=0.5)
    assert _run(pts).result == FAIL


def test_fra_chk_05_fails_on_a_five_degree_offset_point():
    pts = _through()
    pts[5] = MeasurementPoint(frequency=pts[5].frequency, gainDb=0.0, phaseDeg=-5.0, vinAmpl=0.5,
                              voutAmpl=0.5)
    assert _run(pts).result == FAIL


def test_fra_chk_05_tolerance_edge_is_inclusive():
    assert _run(_through(dg=0.5, dp=2.0)).result == PASS
    assert _run(_through(dg=-0.5, dp=-2.0)).result == PASS
    assert _run(_through(dg=0.51)).result == FAIL
    assert _run(_through(dp=2.01)).result == FAIL


@pytest.mark.parametrize(("db", "deg"), [(None, 2.0), (0.5, None), (None, None)])
def test_fra_chk_05_unset_tolerance_gives_not_checked(db, deg):
    assert _run(_through(), db=db, deg=deg).result == NOT
    assert _run(_through(dg=1.0, dp=5.0), db=db, deg=deg).result == NOT


def test_fra_chk_05_no_points_gives_not_checked():
    res = _run([])
    assert res.result == NOT
    assert res.corrections == []


def test_fra_chk_05_corrections_are_the_readings_per_frequency_exactly():
    dt = 1e-9  # channel time offset: phase error 360 * f * dt degrees
    pts = [MeasurementPoint(frequency=f, gainDb=0.01 * i, phaseDeg=360.0 * f * dt, vinAmpl=0.5, voutAmpl=0.5)
           for i, f in enumerate(FREQS)]
    res = _run(pts, db=0.5, deg=5.0)
    assert res.corrections == [SkewCorrection(frequency=p.frequency, gainDb=p.gainDb, phaseDeg=p.phaseDeg)
                               for p in pts]
    for corr, f in zip(res.corrections, FREQS, strict=True):
        assert corr.phaseDeg == 360.0 * f * dt  # exactly, no rounding


def test_fra_chk_05_corrections_are_kept_when_the_check_fails_or_is_not_checked():
    pts = _through(dg=1.0, dp=5.0)
    for res in (_run(pts), _run(pts, db=None, deg=None)):
        assert [c.frequency for c in res.corrections] == FREQS
        assert all(c.gainDb == 1.0 and c.phaseDeg == 5.0 for c in res.corrections)


def test_fra_chk_05_corrections_fit_the_settings_skew_table():
    res = _run(_through(dg=0.1, dp=0.2))
    table = [dataclasses.asdict(c) for c in res.corrections]
    assert Settings(skewTable=table).skew_corrections() == res.corrections


def test_fra_chk_05_result_is_a_frozen_dataclass():
    from fra.selfcheck import ThroughReferenceResult

    assert dataclasses.is_dataclass(ThroughReferenceResult)
    res = _run(_through())
    with pytest.raises(dataclasses.FrozenInstanceError):
        res.result = FAIL  # type: ignore[misc]


def test_fra_chk_05_through_run_on_the_simulator_in_through_mode_passes():
    from fra.sim import ThroughDut

    h = ThroughDut().response(1000.0)
    assert abs(h) == pytest.approx(1.0)
    assert _run(_through()).result == PASS
