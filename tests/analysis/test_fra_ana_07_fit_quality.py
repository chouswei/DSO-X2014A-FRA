"""FRA-ANA-07 FitQuality. Verify: synthetic records with added noise and with a wrong frequency;
fitResidual is reported, and a point above the residual limit has valid = false."""

from __future__ import annotations

import math

import pytest
from fra.analysis import ThresholdUnset, fit_sine, measure_point

from tests.analysis.helpers import make_record

F = 3000.0


def test_fra_ana_07_clean_record_has_near_zero_residual():
    assert fit_sine(make_record(freq=F, actual_frequency=F)).residual < 1e-9


def test_fra_ana_07_residual_is_rms_noise_relative_to_fitted_amplitude():
    amp, sigma = 2.0, 0.1
    fit = fit_sine(make_record(freq=F, amplitude=amp, noise=sigma, seed=5, points=4000, actual_frequency=F))
    assert fit.residual == pytest.approx(sigma / amp, rel=0.1)


def test_fra_ana_07_wrong_frequency_gives_a_large_residual():
    rec = make_record(freq=F, cycles=20.0, actual_frequency=None)
    right = fit_sine(rec, frequency=F)
    wrong = fit_sine(rec, frequency=F * 1.05)
    assert right.residual < 1e-9
    assert wrong.residual > 0.05


def test_fra_ana_07_point_reports_fit_residual_as_larger_of_the_two_channels():
    ins = [make_record(channel=1, freq=F, noise=0.01, seed=1, actual_frequency=F)]
    outs = [make_record(channel=2, freq=F, noise=0.1, seed=2, actual_frequency=F)]
    pt = measure_point(ins, outs, frequency=F, input_amplitude_floor=1e-6, fit_residual_limit=1.0)
    r_in = fit_sine(ins[0]).residual
    r_out = fit_sine(outs[0]).residual
    assert r_out > r_in
    assert pt.fitResidual == pytest.approx(max(r_in, r_out), rel=1e-9)


def test_fra_ana_07_residual_above_limit_marks_point_invalid():
    ins = [make_record(channel=1, freq=F, actual_frequency=F)]
    outs = [make_record(channel=2, freq=F, noise=0.3, seed=2, actual_frequency=F)]
    bad = measure_point(ins, outs, frequency=F, input_amplitude_floor=1e-6, fit_residual_limit=0.05)
    assert bad.valid is False
    assert math.isnan(bad.gainDb) and math.isnan(bad.phaseDeg)
    assert bad.fitResidual is not None and bad.fitResidual > 0.05
    ok = measure_point(ins, outs, frequency=F, input_amplitude_floor=1e-6, fit_residual_limit=1.0)
    assert ok.valid is True
    assert not math.isnan(ok.gainDb)


def test_fra_ana_07_bad_input_channel_alone_invalidates_the_point():
    ins = [make_record(channel=1, freq=F, noise=0.3, seed=9, actual_frequency=F)]
    outs = [make_record(channel=2, freq=F, actual_frequency=F)]
    pt = measure_point(ins, outs, frequency=F, input_amplitude_floor=1e-6, fit_residual_limit=0.05)
    assert pt.valid is False


def test_fra_ana_07_wrong_frequency_record_makes_point_invalid():
    ins = [make_record(channel=1, freq=F, cycles=20.0, actual_frequency=None)]
    outs = [make_record(channel=2, freq=F, cycles=20.0, actual_frequency=None)]
    # the point is measured at a requested frequency 5 percent away from the true one
    pt = measure_point(ins, outs, frequency=F * 1.05, input_amplitude_floor=1e-6, fit_residual_limit=0.01)
    assert pt.valid is False


def test_fra_ana_07_limit_unset_refuses_without_default():
    ins = [make_record(channel=1, freq=F, actual_frequency=F)]
    outs = [make_record(channel=2, freq=F, actual_frequency=F)]
    with pytest.raises(ThresholdUnset):
        measure_point(ins, outs, frequency=F, input_amplitude_floor=1e-6, fit_residual_limit=None)
