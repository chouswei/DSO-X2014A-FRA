"""T3: waveform records of a known device under test: Bode result, DUT modes, hardware effects."""
from __future__ import annotations

import math
from typing import Any

import pytest

from tests.sim.helpers import (
    cmd,
    decode_block,
    error_queue,
    fit_sine,
    make_sim,
    measure,
    sim_api,
    stimulate,
    to_volts_and_xinc,
)

FC = 1.0 / (2 * math.pi * 1000.0 * 100e-9)  # default RC corner, 1591.5 Hz


def test_default_rc_dut_gain_and_phase_at_the_corner() -> None:
    gain, phase = measure(make_sim(), FC)
    assert gain == pytest.approx(-3.01, abs=0.15)
    assert phase == pytest.approx(-45.0, abs=1.0)


@pytest.mark.parametrize("f", [100.0, 500.0, 5000.0, 20000.0])
def test_rc_dut_follows_the_first_order_law(f: float) -> None:
    gain, phase = measure(make_sim(), f, scale=0.3)
    h = 1 / complex(1, f / FC)
    assert gain == pytest.approx(20 * math.log10(abs(h)), abs=0.3)
    assert phase == pytest.approx(math.degrees(math.atan2(h.imag, h.real)), abs=1.5)


def test_rc_values_are_settable() -> None:
    api = sim_api()
    sim = make_sim(dut=api.RcDut(r=2000.0, c=100e-9))
    fc2 = 1.0 / (2 * math.pi * 2000.0 * 100e-9)
    assert measure(sim, fc2)[0] == pytest.approx(-3.01, abs=0.15)
    sim.dut = api.RcDut()
    assert measure(sim, fc2)[0] == pytest.approx(
        20 * math.log10(abs(1 / complex(1, fc2 / FC))), abs=0.3)


def test_through_mode_reads_0_db_0_deg() -> None:
    gain, phase = measure(make_sim(dut=sim_api().ThroughDut()), 3000.0)
    assert gain == pytest.approx(0.0, abs=0.1)
    assert phase == pytest.approx(0.0, abs=0.8)


def test_linear_dut_gives_the_configured_gain_and_phase() -> None:
    sim = make_sim(dut=sim_api().LinearDut(gain_db=-6.0206, phase_deg=30.0))
    gain, phase = measure(sim, 2000.0)
    assert gain == pytest.approx(-6.02, abs=0.15)
    assert phase == pytest.approx(30.0, abs=1.0)


def test_linear_dut_accepts_functions_of_frequency() -> None:
    sim = make_sim(dut=sim_api().LinearDut(gain_db=lambda f: -f / 1000.0, phase_deg=lambda f: -f / 100.0))
    gain, phase = measure(sim, 2000.0)
    assert gain == pytest.approx(-2.0, abs=0.15)
    assert phase == pytest.approx(-20.0, abs=1.0)


def test_channel_time_offset_shifts_the_phase_of_ch2() -> None:
    f, dt = 1000.0, 50e-6
    phase_shift = 360.0 * f * dt  # 18 degrees
    gain, phase = measure(make_sim(dut=sim_api().ThroughDut(), channel_dt_s=dt), f)
    assert phase == pytest.approx(-phase_shift, abs=1.0)
    assert gain == pytest.approx(0.0, abs=0.1)
    _, rc_phase = measure(make_sim(channel_dt_s=dt), f)
    h = 1 / complex(1, f / FC)
    assert rc_phase == pytest.approx(math.degrees(math.atan2(h.imag, h.real)) - phase_shift, abs=1.5)


def test_x10_probe_channel_reads_a_tenth_of_the_amplitude() -> None:
    sim = make_sim(dut=sim_api().ThroughDut(), probe_physical={1: 1.0, 2: 10.0})
    stimulate(sim, 1000.0, vpp=2.0, scale=0.3)
    sim.write(cmd("channelScaleSet", channel=2, scale=0.03))
    sim.write(cmd("digitize", ch_a=1, ch_b=2))
    v1, dt, _ = to_volts_and_xinc(sim, 1)
    v2, _, _ = to_volts_and_xinc(sim, 2)
    assert fit_sine(v2, dt, 1000.0)[0] / fit_sine(v1, dt, 1000.0)[0] == pytest.approx(0.1, rel=0.03)


def test_wgen_output_off_leaves_ch1_without_signal() -> None:
    sim = make_sim()
    stimulate(sim, 1000.0)
    sim.write(cmd("wgenOutputSet", state="OFF"))
    sim.write(cmd("digitize", ch_a=1, ch_b=2))
    v1, dt, _ = to_volts_and_xinc(sim, 1)
    assert fit_sine(v1, dt, 1000.0)[0] < 0.05


def test_noise_is_seeded_and_small() -> None:
    def record(seed: int) -> bytes:
        sim = make_sim(noise_vrms=0.005, seed=seed)
        stimulate(sim, 1000.0)
        sim.write(cmd("waveformSource", channel=1))
        return decode_block(sim.query_block(cmd("waveformData")))

    assert record(7) == record(7)
    assert record(7) != record(8)
    gain, phase = measure(make_sim(noise_vrms=0.005, seed=3), FC)
    assert gain == pytest.approx(-3.01, abs=0.3)
    assert phase == pytest.approx(-45.0, abs=2.0)


def test_noise_free_records_repeat_exactly() -> None:
    sim = make_sim()
    stimulate(sim, 1000.0)
    sim.write(cmd("waveformSource", channel=2))
    first = sim.query_block(cmd("waveformData"))
    sim.write(cmd("digitize", ch_a=1, ch_b=2))
    assert sim.query_block(cmd("waveformData")) == first


def test_too_small_vertical_scale_clips_the_record() -> None:
    sim = make_sim()
    stimulate(sim, 1000.0, vpp=4.0, scale=0.1)
    sim.write(cmd("waveformSource", channel=1))
    data = decode_block(sim.query_block(cmd("waveformData")))
    # FRA-ACQ-06 (desk cadc342): clipped codes are 1 and 255; byte 0 is a hole, never a clip
    assert min(data) == 1 and max(data) == 255
    assert sum(1 for b in data if b in (1, 255)) > 100


def test_adequate_scale_does_not_clip() -> None:
    sim = make_sim()
    stimulate(sim, 1000.0, vpp=4.0, scale=0.6)
    sim.write(cmd("waveformSource", channel=1))
    data = decode_block(sim.query_block(cmd("waveformData")))
    assert 0 < min(data) and max(data) < 255


def test_autoscale_makes_the_signal_fit() -> None:
    sim = make_sim()
    stimulate(sim, 1000.0, vpp=4.0, scale=0.1)
    sim.write(cmd("autoscale"))
    sim.write(cmd("digitize", ch_a=1, ch_b=2))
    for ch in (1, 2):
        sim.write(cmd("waveformSource", channel=ch))
        data = decode_block(sim.query_block(cmd("waveformData")))
        assert 0 < min(data) and max(data) < 255


def test_preamble_describes_the_record() -> None:
    sim = make_sim()
    stimulate(sim, 1000.0, scale=0.3, cycles=8, points=500)
    sim.write(cmd("waveformSource", channel=1))
    pre = sim.query(cmd("waveformPreamble")).split(",")
    assert int(pre[2]) == 500
    timebase = 8 / (10.0 * 1000.0)  # stimulate(): cycles / (10 * f)
    assert float(pre[4]) == pytest.approx(10 * timebase / 500)
    assert float(pre[7]) == pytest.approx(0.3 / 32.0)


def test_record_longer_than_memory_depth_is_cut_to_the_depth() -> None:
    sim = make_sim(memory_depth=500)
    assert float(sim.query(cmd("memoryDepthQuery"))) == 500
    stimulate(sim, 1000.0, points=1000)
    sim.write(cmd("waveformSource", channel=1))
    assert int(sim.query(cmd("waveformPreamble")).split(",")[2]) == 500
    assert len(decode_block(sim.query_block(cmd("waveformData")))) == 500


def test_a_shorter_record_than_the_depth_is_kept() -> None:
    sim = make_sim(memory_depth=5000)
    stimulate(sim, 1000.0, points=250)  # normal points mode: 100, 250, 500 or 1000 (normalPoints)
    assert len(to_volts_and_xinc(sim, 1)[0]) == 250


def test_sample_rate_is_limited_to_the_maximum() -> None:
    sim = make_sim(sample_rate_max=1e5)
    sim.write(cmd("timebaseScaleSet", scale=1e-6))
    sim.write(cmd("waveformPoints", count=1000))
    sim.write(cmd("digitize", ch_a=1, ch_b=2))
    assert float(sim.query(cmd("sampleRateQuery"))) == pytest.approx(1e5)
    sim.write(cmd("waveformSource", channel=1))
    assert float(sim.query(cmd("waveformPreamble")).split(",")[4]) == pytest.approx(1e-5)


def test_record_spacing_follows_points_and_timebase_below_the_maximum() -> None:
    """Rewritten: the record spacing (preamble xincrement), not :ACQuire:SRATe?, follows the points."""
    sim = make_sim()
    sim.write(cmd("timebaseScaleSet", scale=1e-3))
    sim.write(cmd("waveformPoints", count=1000))
    sim.write(cmd("digitize", ch_a=1, ch_b=2))
    sim.write(cmd("waveformSource", channel=1))
    assert float(sim.query(cmd("waveformPreamble")).split(",")[4]) == pytest.approx(1e-5)


def test_single_takes_a_record_like_digitize() -> None:
    sim = make_sim()
    for c in ("wgenFunctionSine", "wgenOutputSet"):
        sim.write(cmd(c, **({"state": "ON"} if c == "wgenOutputSet" else {})))
    sim.write(cmd("wgenFrequencySet", frequency=1000.0))
    sim.write(cmd("wgenAmplitudeSet", amplitude=2.0))
    sim.write(cmd("channelScaleSet", channel=1, scale=0.3))
    sim.write(cmd("timebaseScaleSet", scale=8 / 10000.0))
    sim.write(cmd("acquireSingle"))
    v, dt, n = to_volts_and_xinc(sim, 1)
    assert n == 1000 and fit_sine(v, dt, 1000.0)[0] == pytest.approx(1.0, abs=0.05)
    assert error_queue(sim) == []


# ---------------------------------------------------------------------------------------------
# SCOPEFIX-2 red-first (desk cadc342). Module: src/fra/sim/instrument.py (class SimInstrument).
# ---------------------------------------------------------------------------------------------
def _overdriven(sim: Any, ch: int) -> bytes:
    stimulate(sim, 1000.0, vpp=4.0, scale=0.1)  # both signs of the sine far outside the screen
    sim.write(cmd("waveformSource", channel=ch))
    return decode_block(sim.query_block(cmd("waveformData")))


@pytest.mark.parametrize("ch", [1, 2])
def test_overdriven_record_never_emits_code_zero(ch: int) -> None:
    """FRA-ACQ-06: the ADC codes run 1..255; byte 0 is a hole, never a clip."""
    sim = make_sim(dut=sim_api().ThroughDut())
    data = _overdriven(sim, ch)
    assert min(data) >= 1 and max(data) <= 255
    assert 0 not in data


@pytest.mark.parametrize("ch", [1, 2])
def test_overdrive_clips_exactly_at_1_and_255(ch: int) -> None:
    """FRA-ACQ-06: clipped low is code 1, clipped high is code 255; both appear, 0 never."""
    sim = make_sim(dut=sim_api().ThroughDut())
    data = _overdriven(sim, ch)
    assert 1 in data and 255 in data
    assert 0 not in data
