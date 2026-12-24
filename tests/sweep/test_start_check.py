"""FRA-SWP-07 (instrument range check) and the engine's start check (CheckStart) of FRA-SWP-14.

Desk text:
  FRA-SWP-07 "The sweep engine shall refuse to start a sweep whose start frequency is below the WaveGen sine
             minimum, whose stop frequency is above the WaveGen sine maximum, or whose channel number is above
             the number of analog channels." While a limit is unset its test is unchecked. The refusal sets
             lastFault = startRefused.
  CheckStart (action def, desk) "A refusal leaves the state unchanged and sets SweepStatus.startRefusal and
             lastFault = startRefused" and comes before any SCPI that turns the output on.
  FRA-SWP-14 (rule owner: T1; the engine runs it): an unset waveGenAmplitudeMax or dutMaxInput gives
             refusedLimitsUnset; an amplitude outside the WaveGen range of the load, or a peak at the DUT
             above dutMaxInput, gives refusedStimulusLimit. Peak positive (open) = offset + amp/2, negative =
             amp/2 - offset, both times 2 for the fiftyOhm load, times dividerRatio = Zin / (Zsource + Zin)
             when both impedances are set, else 1.
Keeper rules pinned here: a NaN or non-finite frequency is refused before any command; an unset engine number
(retry limit, point timeout, safe-stop bound) refuses the start.
"""
from __future__ import annotations

import math

import pytest

from fra.contracts import (
    LinkEvent,
    LinkEventKind,
    OutputLoad,
    StartRefusal,
    SweepCommandCode,
    SweepConfig,
    SweepFault,
    SweepStateName,
    SweepStatus,
)

from .helpers import ACQUIRE_IDS, ON_TEXT, Rig, cmd, rig, sweep_api

ST = SweepStateName


def _refused(r: Rig, expected: StartRefusal | None = None, **over: object) -> None:
    """Post the setup with the overrides, start, and check the refusal and that nothing went on."""
    r.connect()
    n = len(r.statuses)
    mark = r.mark()
    r.post(r.config(**over), cmd(SweepCommandCode.requestStart))
    assert r.wait_for(lambda: any(s.startRefusal is not None for s in r.statuses[n:])), r.statuses
    s = next(s for s in r.statuses[n:] if s.startRefusal is not None)
    if expected is not None:
        assert s.startRefusal is expected
    assert s.lastFault is SweepFault.startRefused
    assert s.stateName is ST.ready  # a refusal leaves the state unchanged
    ids = r.ids_since(mark)
    assert not any(i in ACQUIRE_IDS or i == "wgenFrequencySet" for i in ids)
    assert ON_TEXT not in r.texts_since(mark)  # before any SCPI that turns the output on
    assert not r.sim.output_is_on()


def _accepted(r: Rig, **over: object) -> None:
    r.connect()
    n = len(r.statuses)
    r.post(r.config(**over), cmd(SweepCommandCode.requestStart))
    assert r.wait_state(ST.sweeping, since=n)
    assert not any(s.startRefusal is not None for s in r.statuses[n:])
    r.post(cmd(SweepCommandCode.requestStop))
    assert r.wait_state(ST.ready, since=n)


# ----- FRA-SWP-07 ---------------------------------------------------------------------------


def test_fra_swp_07_start_below_the_sine_minimum_is_refused() -> None:
    with rig() as r:
        _refused(r, StartRefusal.refusedInstrumentLimit, wavegenSineMin=11.0)


def test_fra_swp_07_stop_above_the_sine_maximum_is_refused() -> None:
    with rig() as r:
        _refused(r, StartRefusal.refusedInstrumentLimit, wavegenSineMax=94.0)


@pytest.mark.parametrize("over", [{"inputChannel": 3}, {"outputChannel": 3}])
def test_fra_swp_07_a_channel_above_the_channel_count_is_refused(over: dict[str, int]) -> None:
    with rig() as r:
        _refused(r, StartRefusal.refusedInstrumentLimit, **over)


def test_fra_swp_07_values_at_the_limit_are_accepted() -> None:
    with rig(wavegenSineMin=10.0, wavegenSineMax=95.0) as r:
        r.connect()
        r.start_and_wait()
        assert len(r.sink.points) == 6


def test_fra_swp_07_an_unset_limit_leaves_its_test_unchecked() -> None:
    with rig() as r:
        _accepted(r, wavegenSineMax=None, startFrequency=10.0, stopFrequency=30e6, pointsPerDecade=1)
    with rig() as r:
        _accepted(r, wavegenSineMin=None, startFrequency=10.0)
    with rig() as r:
        _accepted(r, analogChannels=None)


def test_fra_swp_07_the_start_can_be_repeated_after_a_refusal() -> None:
    with rig() as r:
        _refused(r, StartRefusal.refusedInstrumentLimit, wavegenSineMin=11.0)
        n = len(r.statuses)
        r.post(r.config(), cmd(SweepCommandCode.requestStart))
        assert r.wait_state(ST.complete, since=n, timeout=60.0)


# ----- FRA-SWP-14, run by the engine ---------------------------------------------------------


@pytest.mark.parametrize("field", ["wavegenAmplitudeMaxHighZ", "dutMaxInput"])
def test_fra_swp_14_unset_limits_refuse_the_start_with_no_wavegen_on_command(field: str) -> None:
    with rig() as r:
        _refused(r, StartRefusal.refusedLimitsUnset, **{field: None})


def test_fra_swp_14_amplitude_above_the_wavegen_range_is_refused() -> None:
    with rig() as r:
        _refused(r, StartRefusal.refusedStimulusLimit, amplitude=6.0)  # high-Z range is 0.02 to 5.0 Vpp


def test_fra_swp_14_amplitude_below_the_wavegen_range_is_refused() -> None:
    with rig() as r:
        _refused(r, StartRefusal.refusedStimulusLimit, amplitude=0.01)


def test_fra_swp_14_amplitude_uses_the_pair_of_the_chosen_load() -> None:
    with rig() as r:
        # 3.0 Vpp is inside the high-Z range (to 5.0) but outside the 50 ohm range (to 2.5)
        _refused(r, StartRefusal.refusedStimulusLimit, amplitude=3.0, outputLoad=OutputLoad.fiftyOhm)


def test_fra_swp_14_dut_peak_above_the_maximum_is_refused_high_z() -> None:
    with rig() as r:
        _refused(r, StartRefusal.refusedStimulusLimit, amplitude=4.0, dutMaxInput=1.5)  # peak 2.0 V


def test_fra_swp_14_fifty_ohm_setting_doubles_the_open_circuit_peak() -> None:
    with rig() as r:
        _refused(r, StartRefusal.refusedStimulusLimit, amplitude=2.0, outputLoad=OutputLoad.fiftyOhm,
                 dutMaxInput=1.5)  # open peak 2 * 1.0 = 2.0 V
    with rig() as r:
        _accepted(r, amplitude=2.0, outputLoad=OutputLoad.highImpedance, dutMaxInput=1.5)  # peak 1.0 V


@pytest.mark.parametrize("offset", [1.5, -1.5])
def test_fra_swp_14_offset_adds_to_the_peak_on_either_side(offset: float) -> None:
    with rig() as r:
        # amplitude 2.0 Vpp: positive peak 1.0 + offset, negative peak 1.0 - offset; one side is 2.5 V
        _refused(r, StartRefusal.refusedStimulusLimit, amplitude=2.0, offset=offset, dutMaxInput=2.4)


def test_fra_swp_14_divider_ratio_applies_only_when_both_impedances_are_set() -> None:
    both = {"sourceImpedance": 50.0, "dutInputImpedance": 50.0}  # ratio 0.5: peak 2.0 V becomes 1.0 V
    with rig() as r:
        _accepted(r, amplitude=4.0, dutMaxInput=1.5, **both)
    for one in ({"sourceImpedance": 50.0}, {"dutInputImpedance": 50.0}, {}):
        with rig() as r:
            _refused(r, StartRefusal.refusedStimulusLimit, amplitude=4.0, dutMaxInput=1.5, **one)


# ----- keeper rules --------------------------------------------------------------------------


def test_fra_swp_12_a_non_finite_frequency_is_refused_before_any_command() -> None:
    """SweepConfig refuses NaN itself, so the config is forced here: the engine must not trust it.
    Either the engine refuses the start (startRefusal) or it refuses the setup (error event); in no case
    does a command carrying a non-finite number, or a sweep over it, reach the instrument."""
    for bad in (math.nan, math.inf, -math.inf, 0.0, -5.0):
        with rig() as r:
            r.connect()
            n_items = len(r.items)
            mark = r.mark()
            cfg: SweepConfig = r.config()
            object.__setattr__(cfg, "startFrequency", bad)
            r.post(cfg, cmd(SweepCommandCode.requestStart))
            assert r.wait_for(lambda: any(
                (isinstance(i, SweepStatus) and i.startRefusal is not None)
                or (isinstance(i, LinkEvent) and i.kind is LinkEventKind.error) for i in r.items[n_items:]))
            r.post(cmd(SweepCommandCode.requestStop))
            r.wait_for(lambda: r.last is not None and r.last.stateName is ST.ready)
            for text in r.texts_since(mark):
                assert "nan" not in text.lower() and "inf" not in text.lower(), text


def test_fra_swp_12_sweep_frequencies_refuses_a_non_finite_or_non_positive_input() -> None:
    f = sweep_api().sweep_frequencies
    for start, stop, ppd in [(math.nan, 95.0, 5), (10.0, math.inf, 5), (0.0, 95.0, 5), (-1.0, 95.0, 5),
                             (10.0, 5.0, 5), (10.0, 95.0, 0)]:
        with pytest.raises(ValueError):
            f(start, stop, ppd)


@pytest.mark.parametrize("field", ["retryLimit", "pointTimeout", "safeStopBound"])
def test_fra_swp_09_an_unset_engine_number_refuses_the_start(field: str) -> None:
    with rig(**{field: None}) as r:
        _refused(r, None)
