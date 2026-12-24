"""Red-first checks for the RC self-check (FRA-CHK-01, -02, -04).

PUBLIC API THE PERFORMER MUST IMPLEMENT
=======================================
module ``fra.selfcheck`` (package ``src/fra/selfcheck/``) exports:

* ``rc_corner_frequency(r_ohm, c_farad) -> float``   RcCornerFrequency, fc = 1 / (2 pi R C) in Hz.
* ``rc_expected_gain(f_hz, fc_hz) -> float``         RcExpectedGain, linear, 1 / sqrt(1 + (f/fc)^2).
* ``rc_expected_phase(f_hz, fc_hz) -> float``        RcExpectedPhase, in RADIANS, -atan(f/fc)
                                                     (the check converts to degrees itself).
* ``RcSelfCheck(settings: fra.settings.Settings)``
    ``check(points: Sequence[MeasurementPoint]) -> SelfCheckResult``
    ``run(store) -> SelfCheckResult``      same as ``check(store.snapshot())`` (reads the ResultStore).
  Uses settings.measuredR, measuredC (never nominal values), selfCheckToleranceDb and
  selfCheckTolerancePhaseDeg. Result SelfCheckResult["pass"], ["fail"] or ["notChecked"]:
    * any of measuredR, measuredC, selfCheckToleranceDb, selfCheckTolerancePhaseDeg unset -> notChecked
      (no fallback value), also with no points at all -> notChecked;
    * every point within |measured gain dB - expected gain dB| <= toleranceDb and
      |measured phase - expected phase deg| <= tolerancePhaseDeg -> pass; any point outside -> fail.
Imports nothing from fra.analysis.
"""
from __future__ import annotations

import math

import pytest

from fra.contracts import MeasurementPoint, SelfCheckResult
from fra.settings import Settings

PASS = SelfCheckResult["pass"]
FAIL = SelfCheckResult["fail"]
NOT = SelfCheckResult["notChecked"]

FREQS = [100.0, 500.0, 1000.0, 2000.0, 10000.0, 100000.0]


def _fc(r: float, c: float) -> float:
    return 1.0 / (2.0 * math.pi * r * c)


def _theory(r: float, c: float, dg: float = 0.0, dp: float = 0.0) -> list[MeasurementPoint]:
    fc = _fc(r, c)
    out = []
    for f in FREQS:
        gain_db = 20.0 * math.log10(1.0 / math.sqrt(1.0 + (f / fc) ** 2)) + dg
        phase = -math.degrees(math.atan(f / fc)) + dp
        out.append(MeasurementPoint(frequency=f, gainDb=gain_db, phaseDeg=phase, vinAmpl=0.5, voutAmpl=0.4))
    return out


def _check(settings: Settings):
    from fra.selfcheck import RcSelfCheck

    return RcSelfCheck(settings)


def _set(**kw) -> Settings:
    base = dict(measuredR=1200.0, measuredC=100e-9, selfCheckToleranceDb=0.5, selfCheckTolerancePhaseDeg=2.0)
    base.update(kw)
    return Settings(**base)


class _Store:
    def __init__(self, points):
        self._p = points

    def snapshot(self):
        return list(self._p)


# ---- the calculations ---------------------------------------------------------------------------

def test_fra_chk_01_corner_frequency_from_r_and_c():
    from fra.selfcheck import rc_corner_frequency

    assert rc_corner_frequency(1000.0, 100e-9) == pytest.approx(1591.549430918953)


def test_fra_chk_01_expected_gain_is_linear_and_minus_3_db_at_fc():
    from fra.selfcheck import rc_expected_gain

    fc = 1591.5
    assert rc_expected_gain(fc, fc) == pytest.approx(1 / math.sqrt(2))
    assert 20 * math.log10(rc_expected_gain(fc, fc)) == pytest.approx(-3.0103, abs=1e-4)
    assert rc_expected_gain(0.0, fc) == pytest.approx(1.0)


def test_fra_chk_02_expected_phase_is_in_radians_minus_45_degrees_at_fc():
    from fra.selfcheck import rc_expected_phase

    fc = 1591.5
    assert rc_expected_phase(fc, fc) == pytest.approx(-math.pi / 4)
    assert math.degrees(rc_expected_phase(10 * fc, fc)) == pytest.approx(-math.degrees(math.atan(10)))


# ---- FRA-CHK-01 RcGainMatches -------------------------------------------------------------------

def test_fra_chk_01_gain_passes_on_exact_theory_points():
    assert _check(_set()).check(_theory(1200.0, 100e-9)) == PASS


def test_fra_chk_01_gain_fails_on_a_one_db_perturbation():
    assert _check(_set()).check(_theory(1200.0, 100e-9, dg=1.0)) == FAIL


def test_fra_chk_01_uses_the_measured_r_not_the_nominal_one():
    pts_nominal = _theory(1000.0, 100e-9)  # the curve of the nominal part
    s = _set(selfCheckToleranceDb=0.1, selfCheckTolerancePhaseDeg=0.5)
    assert _check(s).check(pts_nominal) == FAIL  # measured R is 1200
    assert _check(s).check(_theory(1200.0, 100e-9)) == PASS


def test_fra_chk_01_gain_tolerance_edge_is_inclusive_and_one_bad_point_fails():
    pts = _theory(1200.0, 100e-9)
    ok = [*pts[:-1], MeasurementPoint(**{**pts[-1].__dict__, "gainDb": pts[-1].gainDb + 0.4})]
    bad = [*pts[:-1], MeasurementPoint(**{**pts[-1].__dict__, "gainDb": pts[-1].gainDb + 0.6})]
    assert _check(_set()).check(ok) == PASS
    assert _check(_set()).check(bad) == FAIL


# ---- FRA-CHK-02 RcPhaseMatches ------------------------------------------------------------------

def test_fra_chk_02_phase_passes_on_exact_theory_points():
    assert _check(_set()).check(_theory(1200.0, 100e-9)) == PASS


def test_fra_chk_02_phase_fails_on_a_five_degree_perturbation():
    assert _check(_set()).check(_theory(1200.0, 100e-9, dp=5.0)) == FAIL


def test_fra_chk_02_phase_is_compared_in_degrees_not_radians():
    # Radians instead of degrees would be a large error at the high-frequency points.
    fc = _fc(1200.0, 100e-9)
    pts = [MeasurementPoint(frequency=f, gainDb=0.0, phaseDeg=-math.atan(f / fc), vinAmpl=1.0, voutAmpl=1.0)
           for f in FREQS]
    assert _check(_set(selfCheckToleranceDb=1000.0)).check(pts) == FAIL


# ---- FRA-CHK-04 SelfCheckOwner ------------------------------------------------------------------

@pytest.mark.parametrize(
    "name", ["measuredR", "measuredC", "selfCheckToleranceDb", "selfCheckTolerancePhaseDeg"]
)
def test_fra_chk_04_unset_value_gives_not_checked(name):
    s = _set(**{name: None})
    assert _check(s).check(_theory(1200.0, 100e-9)) == NOT
    assert _check(s).check(_theory(1200.0, 100e-9, dg=1.0, dp=5.0)) == NOT  # even off the curve


def test_fra_chk_04_default_settings_give_not_checked():
    assert _check(Settings()).check(_theory(1000.0, 100e-9)) == NOT


def test_fra_chk_04_no_points_gives_not_checked():
    assert _check(_set()).check([]) == NOT


def test_fra_chk_04_run_reads_the_store_snapshot():
    from fra.selfcheck import RcSelfCheck

    chk = RcSelfCheck(_set())
    assert chk.run(_Store(_theory(1200.0, 100e-9))) == PASS
    assert chk.run(_Store(_theory(1200.0, 100e-9, dg=1.0))) == FAIL
    assert chk.run(_Store([])) == NOT


def test_fra_chk_04_works_with_the_real_result_store():
    from fra.selfcheck import RcSelfCheck
    from fra.store import ResultStore

    store = ResultStore()
    for p in _theory(1200.0, 100e-9):
        store.on_point(p)
    assert RcSelfCheck(_set()).run(store) == PASS


def test_fra_chk_04_self_check_does_not_depend_on_the_analysis_package():
    # Checked in a fresh interpreter so other tests that imported fra.analysis
    # earlier in this process cannot change the result.
    import subprocess
    import sys

    code = (
        "import sys\n"
        "import fra.selfcheck\n"
        "bad = [m for m in sys.modules if m == 'fra.analysis' or m.startswith('fra.analysis.')]\n"
        "assert not bad, bad\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
