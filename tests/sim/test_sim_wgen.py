"""T3: WaveGen model: output state, read-back that may differ from the request."""
from __future__ import annotations

import pytest

from tests.sim.helpers import cmd, error_queue, make_sim


def test_output_is_off_at_power_up_and_follows_on_off() -> None:
    sim = make_sim()
    assert sim.output_is_on() is False
    assert sim.query(cmd("wgenOutputQuery")) == "0"
    sim.write(cmd("wgenOutputSet", state="ON"))
    assert sim.output_is_on() is True
    assert sim.query(cmd("wgenOutputQuery")) == "1"
    sim.write(cmd("wgenOutputSet", state="OFF"))
    assert sim.output_is_on() is False


@pytest.mark.parametrize("on,off", [("1", "0"), ("on", "off"), ("ON", "OFF")])
def test_output_state_spellings(on: str, off: str) -> None:
    sim = make_sim()
    sim.write(cmd("wgenOutputSet", state=on))
    assert sim.output_is_on()
    sim.write(cmd("wgenOutputSet", state=off))
    assert not sim.output_is_on()


def test_bad_output_state_is_an_error_and_changes_nothing() -> None:
    sim = make_sim()
    sim.write(cmd("wgenOutputSet", state="MAYBE"))
    assert not sim.output_is_on()
    assert error_queue(sim) == ['-224,"Illegal parameter value"']


def test_frequency_read_back_equals_request_by_default() -> None:
    sim = make_sim()
    sim.write(cmd("wgenFrequencySet", frequency=1234.5))
    assert float(sim.query(cmd("wgenFrequencyQuery"))) == pytest.approx(1234.5)


def test_frequency_read_back_differs_by_the_settable_offset() -> None:
    sim = make_sim(freq_offset_hz=0.75)
    sim.write(cmd("wgenFrequencySet", frequency=1000.0))
    assert float(sim.query(cmd("wgenFrequencyQuery"))) == pytest.approx(1000.75)
    assert sim.wgen.frequency_hz == 1000.0
    assert sim.wgen.actual_frequency_hz == pytest.approx(1000.75)
    sim.freq_offset_hz = -2.0
    assert float(sim.query(cmd("wgenFrequencyQuery"))) == pytest.approx(998.0)


def test_actual_frequency_drives_the_waveform() -> None:
    from tests.sim.helpers import fit_sine, stimulate, to_volts_and_xinc

    sim = make_sim(freq_offset_hz=200.0)
    stimulate(sim, 1000.0, vpp=2.0, scale=0.3, cycles=8)
    v, dt, _ = to_volts_and_xinc(sim, 1)
    amp_at_actual, _ = fit_sine(v, dt, 1200.0)
    amp_at_request, _ = fit_sine(v, dt, 1000.0)
    assert amp_at_actual == pytest.approx(1.0, abs=0.05)
    assert amp_at_request < 0.5 * amp_at_actual
