"""FRA-STIM-01, -02, -08: WaveGenControl (red-first; public API in helpers.py docstring).

FRA-STIM-01 "The WaveGen shall output a sine wave."
FRA-STIM-02 amplitude (Vpp at the output load), offset and load (50 ohm or high impedance) are set
            to the user values; a stimulus beyond the instrument limits is refused (T5 plan row).
FRA-STIM-08 after each frequency setting the actual frequency comes back in OutputReply.actualFrequency.

Load tokens (``:WGEN:OUTPut:LOAD``): the table gives only the placeholder; the performer maps
highImpedance -> ONEMeg and fiftyOhm -> FIFTy (the instrument's own words). Provisional until a
SCOPEFIX puts the tokens in the table.

Stimulus limit rule (T5 plan row): peak = |offset +- amp/2| * (2 if 50 ohm) * dividerRatio, with
dividerRatio = Zin / (Zsource + Zin) when both are set, else 1; refused when peak > dutMaxInput.
"""
from __future__ import annotations

import pytest

from fra.contracts import OutputLoad, SetOutputResult
from fra.sim import RcDut
from tests.instrument.helpers import (
    bench,
    expected_gain_phase,
    make_acquisition,
    make_limits,
    make_settings,
    make_wavegen,
    request,
    stimulus,
)

HIGHZ = OutputLoad.highImpedance
FIFTY = OutputLoad.fiftyOhm


def _ids(b):  # type: ignore[no-untyped-def]
    return [i for i in b.ids() if i != "errorQuery"]


# ----- FRA-STIM-01 -----------------------------------------------------------------------
def test_fra_stim_01_selects_sine_before_output_on() -> None:
    with bench() as b:
        reply = make_wavegen(b.link, make_limits()).apply(stimulus())
        ids = _ids(b)
        assert reply.result is SetOutputResult.applied
        assert "wgenFunctionSine" in ids
        assert ids.index("wgenFunctionSine") < ids.index("wgenOutputSet")
        assert b.sim.wgen.function.upper().startswith("SIN")
        assert b.sim.wgen.output_on is True


def test_fra_stim_01_every_command_comes_from_the_table() -> None:
    with bench() as b:
        make_wavegen(b.link, make_limits()).apply(stimulus())
        assert all(i is not None for i in b.ids())


# ----- FRA-STIM-02 -----------------------------------------------------------------------
def test_fra_stim_02_sets_amplitude_offset_frequency() -> None:
    with bench() as b:
        reply = make_wavegen(b.link, make_limits()).apply(stimulus(2500.0, amplitude=1.5, offset=0.25))
        assert reply.result is SetOutputResult.applied
        assert b.sim.wgen.amplitude_vpp == pytest.approx(1.5)
        assert b.sim.wgen.offset_v == pytest.approx(0.25)
        assert b.sim.wgen.frequency_hz == pytest.approx(2500.0)


def test_fra_stim_02_all_settings_precede_output_on() -> None:
    with bench() as b:
        make_wavegen(b.link, make_limits()).apply(stimulus())
        ids = _ids(b)
        last = ids.index("wgenOutputSet")
        for needed in ("wgenAmplitudeSet", "wgenOffsetSet", "wgenLoadSet", "wgenFrequencySet"):
            assert needed in ids and ids.index(needed) < last, needed
        assert ids.index("wgenFrequencyQuery") > ids.index("wgenFrequencySet")


def test_fra_stim_02_load_high_impedance_and_fifty_differ() -> None:
    with bench() as b:
        make_wavegen(b.link, make_limits(HIGHZ)).apply(stimulus(load=HIGHZ))
        assert b.sim.wgen.load.upper().startswith("ONEM")
    with bench() as b:
        make_wavegen(b.link, make_limits(FIFTY)).apply(stimulus(load=FIFTY, amplitude=1.0))
        assert b.sim.wgen.load.upper().startswith("FIFT")


def test_fra_stim_02_output_off_switches_output_off() -> None:
    with bench() as b:
        gen = make_wavegen(b.link, make_limits())
        gen.apply(stimulus())
        assert b.sim.wgen.output_on is True
        reply = gen.apply(stimulus(on=False))
        assert reply.result is SetOutputResult.applied
        assert b.sim.wgen.output_on is False


@pytest.mark.parametrize(
    "setting, limits_over",
    [
        (stimulus(amplitude=5.5), {}),  # above waveGenAmplitudeMax (high-Z test limit 5 Vpp)
        (stimulus(amplitude=0.01), {}),  # below waveGenAmplitudeMin (0.02)
        (stimulus(frequency=25e6), {}),  # above waveGenSineMax
        (stimulus(frequency=0.01), {}),  # below waveGenSineMin
        (stimulus(amplitude=2.5), {"dutMaxInput": 1.0}),  # peak 1.25 V > 1 V
        (stimulus(amplitude=1.0, offset=0.8), {"dutMaxInput": 1.0}),  # peak 1.3 V
        (stimulus(amplitude=1.0, offset=-0.8), {"dutMaxInput": 1.0}),  # negative peak -1.3 V
        (stimulus(load=FIFTY, amplitude=1.2), {"dutMaxInput": 1.0}),  # 50 ohm doubles: 1.2 V
        (stimulus(), {"waveGenAmplitudeMax": None}),  # unset limit refuses, no default
        (stimulus(), {"dutMaxInput": None}),  # unset limit refuses, no default
    ],
)
def test_fra_stim_02_over_limit_is_refused_and_nothing_is_sent(setting, limits_over) -> None:  # type: ignore[no-untyped-def]
    with bench() as b:
        reply = make_wavegen(b.link, make_limits(setting.outputLoad, **limits_over)).apply(setting)
        assert reply.result is SetOutputResult.refused
        assert reply.actualFrequency is None
        assert b.ids() == []  # not a single SCPI command


def test_fra_stim_02_boundary_peak_equal_to_limit_is_applied() -> None:
    with bench() as b:
        # 50 ohm, 1.0 Vpp: peak 0.5 * 2 = 1.0 V, not above dutMaxInput 1.0
        reply = make_wavegen(b.link, make_limits(FIFTY, dutMaxInput=1.0)).apply(
            stimulus(load=FIFTY, amplitude=1.0))
        assert reply.result is SetOutputResult.applied


def test_fra_stim_02_divider_ratio_counts_when_both_impedances_set() -> None:
    setting = stimulus(amplitude=3.0)  # peak 1.5 V undivided
    with bench() as b:
        refused = make_wavegen(b.link, make_limits(dutMaxInput=1.0)).apply(setting)
        assert refused.result is SetOutputResult.refused
    with bench() as b:  # Zin 50, Zsource 50 -> ratio 0.5 -> 0.75 V
        ok = make_wavegen(
            b.link, make_limits(dutMaxInput=1.0, sourceImpedance=50.0, dutInputImpedance=50.0)
        ).apply(setting)
        assert ok.result is SetOutputResult.applied


def test_fra_stim_02_unset_sine_range_or_impedance_leaves_that_check_unchecked() -> None:
    with bench() as b:
        limits = make_limits(waveGenSineMin=None, waveGenSineMax=None)
        assert make_wavegen(b.link, limits).apply(stimulus(25e6)).result is SetOutputResult.applied


# ----- FRA-STIM-08 -----------------------------------------------------------------------
def test_fra_stim_08_reply_carries_the_actual_frequency() -> None:
    with bench(freq_offset_hz=7.5) as b:
        reply = make_wavegen(b.link, make_limits()).apply(stimulus(1000.0))
        assert reply.result is SetOutputResult.applied
        assert reply.actualFrequency == pytest.approx(1007.5, rel=1e-6)


def test_fra_stim_08_frequency_is_read_back_after_it_is_set() -> None:
    with bench() as b:
        make_wavegen(b.link, make_limits()).apply(stimulus(1000.0))
        ids = _ids(b)
        assert ids.index("wgenFrequencyQuery") > ids.index("wgenFrequencySet")


def test_fra_stim_08_failed_read_back_is_never_the_requested_value() -> None:
    with bench() as b:
        b.sim.inject_no_reply("wgenFrequencyQuery", times=None)
        reply = make_wavegen(b.link, make_limits()).apply(stimulus(1000.0))
        assert reply.result in (SetOutputResult.timedOut, SetOutputResult.linkDead)
        assert reply.actualFrequency is None


def test_fra_stim_08_dead_link_gives_no_actual_frequency() -> None:
    with bench() as b:
        b.sim.inject_drop_connection("wgenFrequencySet")
        reply = make_wavegen(b.link, make_limits()).apply(stimulus(1000.0))
        assert reply.result in (SetOutputResult.linkDead, SetOutputResult.timedOut)
        assert reply.actualFrequency is None


def test_fra_stim_08_actual_frequency_makes_the_phase_right() -> None:
    """With the instrument 50 Hz off, the phase is right only when the actual frequency is used."""
    with bench(freq_offset_hz=50.0) as b:
        reply = make_wavegen(b.link, make_limits()).apply(stimulus(1000.0))
        assert reply.actualFrequency == pytest.approx(1050.0, rel=1e-6)
        acq = make_acquisition(b.link, make_settings())
        point, fault = acq.acquire(request(1000.0, actual=reply.actualFrequency))
        assert fault is None and point is not None
        assert point.actualFrequency == pytest.approx(1050.0, rel=1e-6)
        _gain, phase = expected_gain_phase(1050.0, RcDut())
        assert point.phaseDeg == pytest.approx(phase, abs=3.0)
