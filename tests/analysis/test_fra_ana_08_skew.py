"""FRA-ANA-08 ChannelSkewCorrection. Verify: with a synthetic delay of one channel and a stored
correction, corrected gain and phase equal raw minus correction, wrapped to (-180, 180], and the
through-connection reading is about 0 dB and 0 degrees after the correction."""

from __future__ import annotations

import math

import pytest
from fra.analysis import CorrectedResult, apply_channel_correction, measure_point

from fra.contracts.items import SkewCorrection
from tests.analysis.helpers import angle_diff_deg, make_record

FLOOR = 1e-6
LIMIT = 0.5


def _through(freq: float, dt: float):
    """CH1 and CH2 on the same node; CH2 lags CH1 by dt seconds."""
    return (
        [make_record(channel=1, freq=freq, amplitude=0.7, actual_frequency=freq)],
        [make_record(channel=2, freq=freq, amplitude=0.7, delay_s=dt, actual_frequency=freq)],
    )


def test_fra_ana_08_table_subtraction_is_exact():
    table = [SkewCorrection(frequency=1000.0, gainDb=0.25, phaseDeg=-3.0)]
    r = apply_channel_correction(-6.0, 10.0, 1000.0, table)
    assert isinstance(r, CorrectedResult)
    assert r.corrected is True
    assert r.gainDb == pytest.approx(-6.0 - 0.25, abs=1e-12)
    assert r.phaseDeg == pytest.approx(10.0 - (-3.0), abs=1e-12)


def test_fra_ana_08_corrected_phase_wraps_at_the_boundary():
    table = [SkewCorrection(frequency=1000.0, gainDb=0.0, phaseDeg=-20.0)]
    r = apply_channel_correction(0.0, 170.0, 1000.0, table)  # 170 - (-20) = 190 -> -170
    assert r.phaseDeg == pytest.approx(-170.0, abs=1e-9)
    table2 = [SkewCorrection(frequency=1000.0, gainDb=0.0, phaseDeg=20.0)]
    r2 = apply_channel_correction(0.0, -170.0, 1000.0, table2)  # -190 -> 170
    assert r2.phaseDeg == pytest.approx(170.0, abs=1e-9)
    table3 = [SkewCorrection(frequency=1000.0, gainDb=0.0, phaseDeg=180.0)]
    r3 = apply_channel_correction(0.0, 0.0, 1000.0, table3)
    assert r3.phaseDeg == pytest.approx(180.0, abs=1e-9)  # -180 is reported as +180
    assert -180.0 < r3.phaseDeg <= 180.0


def test_fra_ana_08_entry_picked_by_frequency_among_many():
    table = [
        SkewCorrection(frequency=100.0, gainDb=0.1, phaseDeg=-0.1),
        SkewCorrection(frequency=1000.0, gainDb=0.2, phaseDeg=-1.0),
        SkewCorrection(frequency=10000.0, gainDb=0.3, phaseDeg=-10.0),
    ]
    r = apply_channel_correction(0.0, 0.0, 10000.0, table)
    assert r.gainDb == pytest.approx(-0.3)
    assert r.phaseDeg == pytest.approx(10.0)
    assert r.corrected is True


@pytest.mark.parametrize("table", [[], [SkewCorrection(frequency=1000.0, gainDb=1.0, phaseDeg=5.0)]])
def test_fra_ana_08_entry_missing_is_uncorrected_flagged_never_an_exception(table):
    r = apply_channel_correction(-3.0, 20.0, 2000.0, table)
    assert r.corrected is False
    assert r.gainDb == pytest.approx(-3.0)
    assert r.phaseDeg == pytest.approx(20.0)


def test_fra_ana_08_no_interpolation_between_neighbouring_entries():
    table = [
        SkewCorrection(frequency=1000.0, gainDb=1.0, phaseDeg=-10.0),
        SkewCorrection(frequency=3000.0, gainDb=3.0, phaseDeg=-30.0),
    ]
    r = apply_channel_correction(0.0, 0.0, 2000.0, table)  # between the two: nothing invented
    assert r.corrected is False
    assert r.gainDb == 0.0 and r.phaseDeg == 0.0


def test_fra_ana_08_uncorrected_phase_is_still_wrapped():
    r = apply_channel_correction(0.0, 190.0, 5.0, [])
    assert r.corrected is False
    assert r.phaseDeg == pytest.approx(-170.0)


@pytest.mark.parametrize(("freq", "dt"), [(1_000.0, 1e-6), (100_000.0, 50e-9), (1_000_000.0, 20e-9)])
def test_fra_ana_08_channel_delay_gives_phase_error_360_f_dt(freq, dt):
    ins, outs = _through(freq, dt)
    raw = measure_point(ins, outs, frequency=freq, input_amplitude_floor=FLOOR, fit_residual_limit=LIMIT)
    assert raw.gainDb == pytest.approx(0.0, abs=1e-4)
    assert raw.phaseDeg == pytest.approx(-360.0 * freq * dt, abs=1e-3)  # CH2 lags: negative phase


@pytest.mark.parametrize(("freq", "dt"), [(1_000.0, 1e-6), (100_000.0, 50e-9), (1_000_000.0, 20e-9)])
def test_fra_ana_08_table_from_through_run_restores_true_phase(freq, dt):
    # through run -> stored correction
    ins, outs = _through(freq, dt)
    thr = measure_point(ins, outs, frequency=freq, input_amplitude_floor=FLOOR, fit_residual_limit=LIMIT)
    table = [SkewCorrection(frequency=freq, gainDb=thr.gainDb, phaseDeg=thr.phaseDeg)]
    # the through reading itself is about 0 dB and 0 degrees after the correction
    t = apply_channel_correction(thr.gainDb, thr.phaseDeg, freq, table)
    assert t.gainDb == pytest.approx(0.0, abs=1e-9)
    assert t.phaseDeg == pytest.approx(0.0, abs=1e-9)
    # a DUT with true gain -6.0206 dB and phase -40 deg, measured through the same lagging channel
    dut_in = [make_record(channel=1, freq=freq, amplitude=1.0, actual_frequency=freq)]
    dut_out = [make_record(channel=2, freq=freq, amplitude=0.5, phase_deg=-40.0, delay_s=dt,
                           actual_frequency=freq)]
    raw = measure_point(dut_in, dut_out, frequency=freq, input_amplitude_floor=FLOOR,
                        fit_residual_limit=LIMIT)
    assert angle_diff_deg(raw.phaseDeg, -40.0) > 0.5 * 360.0 * freq * dt  # the skew is visible raw
    fixed = apply_channel_correction(raw.gainDb, raw.phaseDeg, freq, table)
    assert fixed.corrected is True
    assert fixed.phaseDeg == pytest.approx(-40.0, abs=2e-3)
    assert fixed.gainDb == pytest.approx(20 * math.log10(0.5), abs=2e-3)


def test_fra_ana_08_phase_near_the_wrap_point_is_restored_across_the_boundary():
    freq, dt = 100_000.0, 100e-9  # 3.6 degrees of skew
    table = [SkewCorrection(frequency=freq, gainDb=0.0, phaseDeg=-360.0 * freq * dt)]
    dut_in = [make_record(channel=1, freq=freq, actual_frequency=freq)]
    dut_out = [make_record(channel=2, freq=freq, amplitude=0.5, phase_deg=178.0, delay_s=dt,
                           actual_frequency=freq)]  # raw = 178 - 3.6 = 174.4
    raw = measure_point(dut_in, dut_out, frequency=freq, input_amplitude_floor=FLOOR,
                        fit_residual_limit=LIMIT)
    fixed = apply_channel_correction(raw.gainDb, raw.phaseDeg, freq, table)
    assert angle_diff_deg(fixed.phaseDeg, 178.0) < 2e-3
    assert -180.0 < fixed.phaseDeg <= 180.0
