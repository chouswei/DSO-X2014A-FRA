"""FRA-ANA-06 InputAmplitudeFloor. Verify: a synthetic input record of vanishing amplitude gives a point
with valid = false and empty gain and phase (NaN in the item; the plot and CSV show it as empty)."""

from __future__ import annotations

import math

import pytest

from fra.analysis import ThresholdUnset, measure_point
from tests.analysis.helpers import make_record

F = 2000.0


def _pair(vin: float, vout: float = 0.5):
    return (
        [make_record(channel=1, freq=F, amplitude=vin, phase_deg=0.0, actual_frequency=F)],
        [make_record(channel=2, freq=F, amplitude=vout, phase_deg=-20.0, actual_frequency=F)],
    )


def test_fra_ana_06_vanishing_input_is_invalid_with_empty_gain_and_phase():
    ins, outs = _pair(1e-9)
    pt = measure_point(ins, outs, frequency=F, input_amplitude_floor=1e-3, fit_residual_limit=0.5)
    assert pt.valid is False
    assert math.isnan(pt.gainDb)
    assert math.isnan(pt.phaseDeg)
    assert pt.vinAmpl == pytest.approx(1e-9, rel=1e-3)


def test_fra_ana_06_input_above_floor_is_valid():
    ins, outs = _pair(0.01)
    pt = measure_point(ins, outs, frequency=F, input_amplitude_floor=1e-3, fit_residual_limit=0.5)
    assert pt.valid is True
    assert not math.isnan(pt.gainDb)
    assert pt.phaseDeg == pytest.approx(-20.0, abs=1e-3)


def test_fra_ana_06_floor_is_a_parameter_not_a_constant():
    ins, outs = _pair(0.01)
    low = measure_point(ins, outs, frequency=F, input_amplitude_floor=1e-3, fit_residual_limit=0.5)
    high = measure_point(ins, outs, frequency=F, input_amplitude_floor=0.05, fit_residual_limit=0.5)
    assert low.valid is True
    assert high.valid is False


@pytest.mark.parametrize("floor", [1e-3, 0.0])
def test_fra_ana_06_zero_input_never_raises_and_is_invalid(floor):
    ins = [make_record(channel=1, freq=F, amplitude=0.0, actual_frequency=F)]
    outs = [make_record(channel=2, freq=F, amplitude=0.5, actual_frequency=F)]
    pt = measure_point(ins, outs, frequency=F, input_amplitude_floor=floor, fit_residual_limit=0.5)
    assert pt.valid is False
    assert math.isnan(pt.gainDb) and math.isnan(pt.phaseDeg)


def test_fra_ana_06_floor_unset_refuses_without_default():
    ins, outs = _pair(0.5)
    with pytest.raises(ThresholdUnset):
        measure_point(ins, outs, frequency=F, input_amplitude_floor=None, fit_residual_limit=0.5)
    assert issubclass(ThresholdUnset, ValueError)
