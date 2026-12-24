"""FRA-ANA-01 SineFit. Verify: synthetic sines are recovered to the numeric precision of the test."""

from __future__ import annotations

import math

import pytest
from fra.analysis import SineFit, fit_sine

from fra.contracts.items import WaveformRecord
from tests.analysis.helpers import angle_diff_deg, make_record

FREQS = [10.0, 100.0, 1_000.0, 10_000.0, 100_000.0, 1_000_000.0]


@pytest.mark.parametrize("freq", FREQS)
@pytest.mark.parametrize("phase", [-170.0, -90.0, -1.0, 0.0, 45.0, 123.4, 179.0])
def test_fra_ana_01_recovers_amplitude_phase_offset(freq, phase):
    rec = make_record(freq=freq, amplitude=0.37, phase_deg=phase, offset=0.05, actual_frequency=freq)
    fit = fit_sine(rec)
    assert isinstance(fit, SineFit)
    assert fit.amplitude == pytest.approx(0.37, rel=1e-6)
    assert angle_diff_deg(fit.phaseDeg, phase) < 1e-4
    assert fit.offset == pytest.approx(0.05, abs=1e-6)
    assert fit.residual < 1e-6
    assert -180.0 < fit.phaseDeg <= 180.0


def test_fra_ana_01_non_integer_cycle_count():
    rec = make_record(freq=1234.5, amplitude=2.0, phase_deg=33.0, cycles=7.3, actual_frequency=1234.5)
    fit = fit_sine(rec)
    assert fit.amplitude == pytest.approx(2.0, rel=1e-6)
    assert angle_diff_deg(fit.phaseDeg, 33.0) < 1e-4


def test_fra_ana_01_phasor_property_matches_amplitude_and_phase():
    fit = fit_sine(make_record(freq=1000.0, amplitude=0.5, phase_deg=60.0, actual_frequency=1000.0))
    expected = 0.5 * complex(math.cos(math.radians(60.0)), math.sin(math.radians(60.0)))
    assert abs(fit.phasor - expected) < 1e-6


def test_fra_ana_01_uses_actual_frequency_not_requested():
    """The stimulus runs 0.1 percent off the requested frequency; the record says so."""
    requested = 1000.0
    actual = 1001.0
    rec = make_record(freq=requested, phase_deg=40.0, cycles=50.0, actual_frequency=actual)
    fit = fit_sine(rec, frequency=requested)  # the record's own frequency must win
    assert angle_diff_deg(fit.phaseDeg, 40.0) < 1e-3
    assert fit.amplitude == pytest.approx(1.0, rel=1e-6)


def test_fra_ana_01_falls_back_to_requested_frequency_only_when_actual_absent():
    """Same 0.1 percent offset, but the record carries no frequency: the fit at the requested
    frequency is visibly wrong (this proves the test above bites on the actual frequency)."""
    requested = 1000.0
    rec_actual = make_record(freq=requested, phase_deg=40.0, cycles=50.0, actual_frequency=1001.0)
    rec = WaveformRecord(
        channel=1,
        sampleInterval=rec_actual.sampleInterval,
        pointCount=rec_actual.pointCount,
        samples=rec_actual.samples,
        actualFrequency=None,
    )
    fit = fit_sine(rec, frequency=requested)
    assert angle_diff_deg(fit.phaseDeg, 40.0) > 1.0
    # and with a record that is truly at the requested frequency the fallback is exact
    ok = fit_sine(make_record(freq=requested, phase_deg=40.0), frequency=requested)
    assert angle_diff_deg(ok.phaseDeg, 40.0) < 1e-4


def test_fra_ana_01_no_frequency_at_all_is_an_error():
    rec = make_record(freq=1000.0)
    assert rec.actualFrequency is None
    with pytest.raises(ValueError):
        fit_sine(rec)


@pytest.mark.parametrize("interval", [None, 0.0, -1e-6])
def test_fra_ana_01_bad_sample_interval_is_an_error(interval):
    rec = WaveformRecord(
        channel=1, sampleInterval=interval, samples=(0.0, 1.0, 0.0, -1.0, 0.0), actualFrequency=1.0
    )
    with pytest.raises(ValueError):
        fit_sine(rec)


def test_fra_ana_01_too_short_record_is_an_error():
    rec = WaveformRecord(channel=1, sampleInterval=1e-3, samples=(0.0, 1.0, 0.0), actualFrequency=100.0)
    with pytest.raises(ValueError):
        fit_sine(rec)


def test_fra_ana_01_noisy_record_recovers_within_noise_bound():
    rec = make_record(
        freq=5000.0, amplitude=1.0, phase_deg=-70.0, noise=0.02, seed=7, actual_frequency=5000.0
    )
    fit = fit_sine(rec)
    # noise sigma 0.02 over 2000 samples: amplitude error ~ 0.02*sqrt(2/2000) = 6e-4
    assert fit.amplitude == pytest.approx(1.0, abs=4e-3)
    assert angle_diff_deg(fit.phaseDeg, -70.0) < 0.5
