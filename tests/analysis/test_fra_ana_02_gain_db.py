"""FRA-ANA-02 GainDb. Verify: gain equals 20*log10 of the known amplitude ratio (6.0206 dB for 2)."""

from __future__ import annotations

import math

import pytest
from fra.analysis import fit_sine, gain_db

from tests.analysis.helpers import make_record


def test_fra_ana_02_ratio_two_is_6_0206_db():
    assert gain_db(2.0, 1.0) == pytest.approx(6.0206, abs=1e-4)


@pytest.mark.parametrize(
    ("aout", "ain", "expected"),
    [(1.0, 1.0, 0.0), (0.5, 1.0, -6.0206), (10.0, 1.0, 20.0), (0.001, 1.0, -60.0), (1.0, 0.1, 20.0)],
)
def test_fra_ana_02_known_ratios(aout, ain, expected):
    assert gain_db(aout, ain) == pytest.approx(expected, abs=1e-3)


def test_fra_ana_02_is_20_log10_of_ratio_exactly():
    assert gain_db(0.37, 1.9) == pytest.approx(20 * math.log10(0.37 / 1.9), rel=1e-12)


@pytest.mark.parametrize(("aout", "ain"), [(1.0, 0.0), (0.0, 1.0), (0.0, 0.0), (1.0, -1.0)])
def test_fra_ana_02_non_positive_amplitude_gives_nan_and_never_raises(aout, ain):
    assert math.isnan(gain_db(aout, ain))


@pytest.mark.parametrize("freq", [10.0, 1_000.0, 1_000_000.0])
def test_fra_ana_02_gain_from_fitted_synthetic_sines(freq):
    rin = make_record(freq=freq, amplitude=0.4, phase_deg=10.0, actual_frequency=freq)
    rout = make_record(channel=2, freq=freq, amplitude=0.8, phase_deg=-20.0, actual_frequency=freq)
    g = gain_db(fit_sine(rout).amplitude, fit_sine(rin).amplitude)
    assert g == pytest.approx(6.0206, abs=1e-3)
