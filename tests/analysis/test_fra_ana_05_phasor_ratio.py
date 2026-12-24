"""FRA-ANA-05 PhasorRatio (also the behaviour of the merged ids FRA-ANA-03 phase wrap and FRA-ANA-04
phasor averaging). Verify: synthetic phasors near +180 and -180 degrees, and at exactly -180; the
phase is always in (-180, 180] and an exact -180 is reported as +180."""

from __future__ import annotations

import cmath
import math

import pytest

from fra.analysis import average_phasors, measure_point, wrap_phase_deg
from fra.contracts.items import MeasurementPoint
from tests.analysis.helpers import angle_diff_deg, make_record

F = 1000.0
FLOOR = 1e-6
LIMIT = 0.5


@pytest.mark.parametrize(
    ("raw", "wrapped"),
    [
        (179.9, 179.9),
        (-179.9, -179.9),
        (180.0, 180.0),
        (-180.0, 180.0),
        (540.0, 180.0),
        (-540.0, 180.0),
        (360.0, 0.0),
        (0.0, 0.0),
        (190.0, -170.0),
        (-190.0, 170.0),
        (-0.0001, -0.0001),
    ],
)
def test_fra_ana_05_wrap_phase_deg(raw, wrapped):
    assert wrap_phase_deg(raw) == pytest.approx(wrapped, abs=1e-9)


def test_fra_ana_05_wrap_never_returns_minus_180():
    for raw in [-180.0, -540.0, -900.0, 180.0, 540.0]:
        out = wrap_phase_deg(raw)
        assert -180.0 < out <= 180.0


def _acq(n: int, gain: float, phase_deg: float, noise: float, seed0: int):
    ins = [
        make_record(channel=1, freq=F, amplitude=1.0, phase_deg=0.0, noise=noise, seed=seed0 + i,
                    actual_frequency=F)
        for i in range(n)
    ]
    outs = [
        make_record(channel=2, freq=F, amplitude=gain, phase_deg=phase_deg, noise=noise,
                    seed=1000 + seed0 + i, actual_frequency=F)
        for i in range(n)
    ]
    return ins, outs


def test_fra_ana_05_point_is_ratio_of_phasors():
    ins, outs = _acq(1, 0.5, -30.0, 0.0, 1)
    pt = measure_point(ins, outs, frequency=F, input_amplitude_floor=FLOOR, fit_residual_limit=LIMIT)
    assert isinstance(pt, MeasurementPoint)
    assert pt.frequency == F
    assert pt.valid is True
    assert pt.gainDb == pytest.approx(-6.0206, abs=1e-3)
    assert pt.phaseDeg == pytest.approx(-30.0, abs=1e-3)
    assert pt.vinAmpl == pytest.approx(1.0, rel=1e-6)
    assert pt.voutAmpl == pytest.approx(0.5, rel=1e-6)
    assert pt.clipped is False
    assert pt.fitResidual is not None and pt.fitResidual < 1e-6


@pytest.mark.parametrize("phase", [179.9, -179.9, 180.0, -180.0, 170.0, -170.0, 0.0, 90.0])
def test_fra_ana_05_phase_always_in_half_open_interval(phase):
    ins, outs = _acq(1, 1.0, phase, 0.0, 3)
    pt = measure_point(ins, outs, frequency=F, input_amplitude_floor=FLOOR, fit_residual_limit=LIMIT)
    assert -180.0 < pt.phaseDeg <= 180.0
    assert angle_diff_deg(pt.phaseDeg, phase) < 1e-3


def test_fra_ana_05_exact_minus_180_is_reported_as_plus_180():
    ins, outs = _acq(1, 1.0, -180.0, 0.0, 3)
    pt = measure_point(ins, outs, frequency=F, input_amplitude_floor=FLOOR, fit_residual_limit=LIMIT)
    assert pt.phaseDeg > 0.0  # +180 side, never -180
    assert pt.phaseDeg == pytest.approx(180.0, abs=1e-3)


def test_fra_ana_05_average_phasors_is_complex_mean():
    a = cmath.rect(1.0, math.radians(10))
    b = cmath.rect(3.0, math.radians(-50))
    assert average_phasors([a, b]) == pytest.approx((a + b) / 2)
    with pytest.raises(ValueError):
        average_phasors([])


def test_fra_ana_05_phasors_at_plus_and_minus_179_average_to_180_not_zero():
    avg = average_phasors([cmath.rect(1.0, math.radians(179)), cmath.rect(1.0, math.radians(-179))])
    assert angle_diff_deg(math.degrees(cmath.phase(avg)), 180.0) < 1e-9
    # the direct mean of the two phases would be 0: the trap this requirement exists for
    assert (179 + -179) / 2 == 0


def test_fra_ana_05_averaging_near_180_never_averages_phase_directly():
    """True phase 180: single acquisitions scatter to +17x and -17x; their direct mean is near 0."""
    ins, outs = _acq(8, 0.5, 180.0, 0.3, 11)
    pt = measure_point(ins, outs, frequency=F, input_amplitude_floor=FLOOR, fit_residual_limit=10.0)
    assert pt.valid
    assert abs(pt.phaseDeg) > 165.0
    assert pt.gainDb == pytest.approx(-6.0206, abs=1.0)


def test_fra_ana_05_averaging_many_noisy_acquisitions_beats_a_single_one():
    true_phase = 30.0
    noise = 0.3
    n = 16
    single_errors = []
    for i in range(n):
        ins, outs = _acq(1, 0.5, true_phase, noise, 100 + i)
        p = measure_point(ins, outs, frequency=F, input_amplitude_floor=FLOOR, fit_residual_limit=10.0)
        single_errors.append(angle_diff_deg(p.phaseDeg, true_phase))
    ins, outs = _acq(n, 0.5, true_phase, noise, 100)
    avg = measure_point(ins, outs, frequency=F, input_amplitude_floor=FLOOR, fit_residual_limit=10.0)
    mean_single = sum(single_errors) / n
    assert angle_diff_deg(avg.phaseDeg, true_phase) < 0.6 * mean_single


def test_fra_ana_05_gain_of_averaged_point_matches_ratio_of_mean_amplitudes():
    ins, outs = _acq(4, 2.0, 10.0, 0.0, 5)
    pt = measure_point(ins, outs, frequency=F, input_amplitude_floor=FLOOR, fit_residual_limit=LIMIT)
    assert pt.gainDb == pytest.approx(6.0206, abs=1e-3)


def test_fra_ana_05_actual_frequency_and_clipped_are_carried_to_the_point():
    ins = [make_record(freq=F, phase_deg=0.0, actual_frequency=1001.0, cycles=50.0)]
    outs = [make_record(channel=2, freq=F, amplitude=0.5, phase_deg=-45.0, actual_frequency=1001.0,
                        cycles=50.0)]
    pt = measure_point(ins, outs, frequency=F, input_amplitude_floor=FLOOR, fit_residual_limit=LIMIT,
                       clipped=True)
    assert pt.frequency == F
    assert pt.actualFrequency == 1001.0
    assert pt.clipped is True
    assert pt.phaseDeg == pytest.approx(-45.0, abs=1e-3)  # the 0.1 percent offset is handled


@pytest.mark.parametrize("freq", [10.0, 100.0, 1e3, 1e4, 1e5, 1e6])
def test_fra_ana_05_known_gain_and_phase_across_10hz_to_1mhz(freq):
    ins = [make_record(channel=1, freq=freq, amplitude=0.8, phase_deg=5.0, actual_frequency=freq)]
    outs = [make_record(channel=2, freq=freq, amplitude=0.2, phase_deg=-85.0, actual_frequency=freq)]
    pt = measure_point(ins, outs, frequency=freq, input_amplitude_floor=FLOOR, fit_residual_limit=LIMIT)
    assert pt.gainDb == pytest.approx(20 * math.log10(0.25), abs=1e-4)
    assert pt.phaseDeg == pytest.approx(-90.0, abs=1e-3)


def test_fra_ana_05_mismatched_acquisition_counts_are_an_error():
    ins, outs = _acq(2, 0.5, 0.0, 0.0, 1)
    with pytest.raises(ValueError):
        measure_point(ins, outs[:1], frequency=F, input_amplitude_floor=FLOOR, fit_residual_limit=LIMIT)
    with pytest.raises(ValueError):
        measure_point([], [], frequency=F, input_amplitude_floor=FLOOR, fit_residual_limit=LIMIT)
