"""FRA-ACQ-01, -03, -04, -07, -09, -10, -11: ScopeAcquisition (red-first; API in helpers.py docstring).

FRA-ACQ-01 measure input and output on the chosen channels.
FRA-ACQ-03 adjust the vertical scale of each used channel so the signal is not clipped.
FRA-ACQ-04 transfer a waveform record of each channel (SOURce, PREamble?, DATA?; the scale factors
           come from the preamble, never assumed).
FRA-ACQ-07 both records of every averaged acquisition come from one acquisition.
FRA-ACQ-09 choose fs and nSamples so cycles = n*f/fs >= N and ppc = fs/f >= P, otherwise samplingRefused.
FRA-ACQ-10 vinAmpl = vinScope * inputFactor, voutAmpl = voutScope * outputFactor, per channel.
FRA-ACQ-11 an absent probe ratio is x1, per channel.

Open desk decisions NOT settled here: od01 (memory depth), od02 (points mode), od03 (averaging method),
od04 (trigger), od05 (acquire/wait pattern: :DIGitize or :SINGle both pass), od10 (fs from xincrement).
Interpretation flags for the owner: "autoScale=False means no rescale" and "ScopeAcquisition does not
retry" (the sweep engine retries) are deductions from the desk text; see the PR body.
"""
from __future__ import annotations

import pytest

from fra.contracts import AcquireFaultKind, ProbeRatio
from tests.instrument.helpers import (
    ACQUIRE_IDS,
    PROVISIONAL_MEMORY_DEPTH,
    PROVISIONAL_MIN_CYCLES,
    PROVISIONAL_MIN_POINTS_PER_CYCLE,
    PROVISIONAL_SAMPLE_RATE_MAX,
    TRANSFER_IDS,
    ScriptedLink,
    acquire_ids,
    bench,
    drive_stimulus,
    expected_gain_phase,
    make_acquisition,
    make_settings,
    numbers_after,
    preamble_text,
    request,
    sine_codes,
)


def _plan(f: float, **over):  # type: ignore[no-untyped-def]
    from fra.instrument.sampling import plan_sampling

    kw = dict(
        min_cycles=PROVISIONAL_MIN_CYCLES,
        min_points_per_cycle=PROVISIONAL_MIN_POINTS_PER_CYCLE,
        sample_rate_max=PROVISIONAL_SAMPLE_RATE_MAX,
        memory_depth=PROVISIONAL_MEMORY_DEPTH,
    )
    kw.update(over)
    return plan_sampling(f, **kw)


def _wrap(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


def _steps(b):  # type: ignore[no-untyped-def]
    return [(i, t) for i, t in zip(b.ids(), b.log(), strict=True) if i != "errorQuery"]


# ----- FRA-ACQ-01 ------------------------------------------------------------------------
@pytest.mark.parametrize("f", [1000.0, 5000.0])
def test_fra_acq_01_measures_gain_and_phase_of_the_chosen_channels(f: float) -> None:
    with bench() as b:
        drive_stimulus(b.sim, f, 2.0)
        point, fault = make_acquisition(b.link).acquire(request(f))
        gain, phase = expected_gain_phase(f)
        assert fault is None and point is not None
        assert point.frequency == pytest.approx(f)
        assert point.gainDb == pytest.approx(gain, abs=0.5)
        assert _wrap(point.phaseDeg - phase) == pytest.approx(0.0, abs=5.0)
        assert point.vinAmpl == pytest.approx(1.0, rel=0.1)  # 2 Vpp -> 1 V peak at CH1


def test_fra_acq_01_swapped_channels_invert_gain_and_phase() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0, 2.0)
        acq = make_acquisition(b.link)
        fwd, f1 = acq.acquire(request(1000.0))
        rev, f2 = acq.acquire(request(1000.0, inp=2, out=1))
        assert f1 is None and f2 is None and fwd is not None and rev is not None
        assert rev.gainDb == pytest.approx(-fwd.gainDb, abs=0.5)
        assert _wrap(rev.phaseDeg + fwd.phaseDeg) == pytest.approx(0.0, abs=5.0)


def test_fra_acq_01_transfers_both_requested_channels() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        make_acquisition(b.link).acquire(request(1000.0, inp=2, out=1, auto=False))
        sources = [t for i, t in _steps(b) if i == "waveformSource"]
        assert sorted(s[-1] for s in sources) == ["1", "2"]


# ----- FRA-ACQ-03 ------------------------------------------------------------------------
def _scales_at_acquires(b) -> list[dict[int, float]]:  # type: ignore[no-untyped-def]
    """Vertical scale of every channel at the moment of each acquire command."""
    state: dict[int, float] = {}
    out: list[dict[int, float]] = []
    for i, t in _steps(b):
        up = t.upper()
        if up.startswith(":CHAN") and ":SCAL" in up:
            state[int(up[len(":CHANNEL")])] = float(t.split()[-1])
        if i in ACQUIRE_IDS:
            out.append(dict(state))
    return out


def test_fra_acq_03_sets_the_vertical_scale_of_each_used_channel() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0, 2.0)
        point, fault = make_acquisition(b.link).acquire(request(1000.0))
        assert fault is None and point is not None
        last = _scales_at_acquires(b)[-1]
        assert set(last) >= {1, 2}  # explicit setup for both channels, not the reset state
        assert b.sim.vertical_scale(1) == pytest.approx(last[1])
        # the 1 V peak at CH1 must fit: 8 divisions on screen, the peak under +-4 div
        assert 4.0 * last[1] > 1.0


def test_fra_acq_03_a_clipped_record_makes_the_scale_larger_and_acquires_again() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0, 2.0)
        b.sim.inject_clip_record(1, times=1)
        point, fault = make_acquisition(b.link).acquire(request(1000.0, auto=True))
        scales = _scales_at_acquires(b)
        assert len(scales) >= 2
        assert scales[1][1] > scales[0][1]
        assert fault is None and point is not None and point.clipped is False
        assert point.gainDb == pytest.approx(expected_gain_phase(1000.0)[0], abs=0.5)


def test_fra_acq_03_persistent_clip_stops_and_reports_clipped() -> None:
    """A record that clips whatever the scale (a scripted link): the rescale loop is bounded."""
    link = ScriptedLink({1: sine_codes(1000, 10, 127), 2: sine_codes(1000, 10, 60)}, preamble_text())
    point, fault = make_acquisition(link).acquire(request(1000.0, auto=True))
    acquisitions = [t for t in link.sent if t.upper().startswith((":DIG", ":SING"))]
    assert 1 <= len(acquisitions) <= 50
    assert fault is not None and fault.kind is AcquireFaultKind.clipped
    assert point is not None and point.clipped is True


def test_fra_acq_03_auto_scale_off_does_not_rescale_after_the_first_acquisition() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0, 2.0)
        b.sim.inject_clip_record(1, times=None)
        point, fault = make_acquisition(b.link).acquire(request(1000.0, auto=False))
        assert len(acquire_ids(b.ids())) == 1
        assert point is not None and point.clipped is True
        assert fault is not None and fault.kind is AcquireFaultKind.clipped


# ----- FRA-ACQ-04 ------------------------------------------------------------------------
def test_fra_acq_04_transfer_is_source_preamble_data_for_each_channel() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        make_acquisition(b.link).acquire(request(1000.0, auto=False))
        ids = [i for i in b.ids() if i in ACQUIRE_IDS + TRANSFER_IDS]
        assert len(ids) == 1 + 6
        assert ids[0] in ACQUIRE_IDS
        assert ids[1:] == ["waveformSource", "waveformPreamble", "waveformData"] * 2


def test_fra_acq_04_scale_factors_come_from_the_preamble() -> None:
    """yref 100, yinc 0.02, yorigin 0.5 and xinc from the preamble, not the defaults."""
    from fra.instrument.records import decode_record, parse_preamble

    text = "0,0,4,1,2.5e-06,0,0,0.02,0.5,100"
    pre = parse_preamble(text)
    assert (pre.points, pre.xincrement, pre.xorigin, pre.xreference) == (4, 2.5e-06, 0.0, 0.0)
    assert (pre.yincrement, pre.yorigin, pre.yreference) == (0.02, 0.5, 100.0)
    rec = decode_record(1, pre, bytes([100, 150, 50, 0]), actual_frequency=1007.5)
    assert rec.channel == 1 and rec.pointCount == 4
    assert rec.sampleInterval == pytest.approx(2.5e-06)
    assert rec.yIncrement == pytest.approx(0.02) and rec.yOrigin == pytest.approx(0.5)
    assert list(rec.samples) == pytest.approx([0.5, 1.5, -0.5, -1.5])
    assert rec.actualFrequency == pytest.approx(1007.5)


def test_fra_acq_04_bad_preamble_is_a_value_error() -> None:
    from fra.instrument.records import parse_preamble

    for bad in ("", "1,2,3", "0,0,x,1,1,0,0,1,0,128"):
        with pytest.raises(ValueError):
            parse_preamble(bad)


# ----- FRA-ACQ-07 ------------------------------------------------------------------------
def test_fra_acq_07_each_average_is_one_acquisition_of_both_channels() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        point, fault = make_acquisition(b.link).acquire(request(1000.0, averages=3, auto=False))
        assert fault is None and point is not None
        ids = [i for i in b.ids() if i in ACQUIRE_IDS + TRANSFER_IDS]
        one = ["waveformSource", "waveformPreamble", "waveformData"] * 2
        assert len(ids) == 3 * 7
        for k in range(3):
            chunk = ids[7 * k: 7 * k + 7]
            assert chunk[0] in ACQUIRE_IDS and chunk[1:] == one


def test_fra_acq_07_digitize_names_both_channels() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        make_acquisition(b.link).acquire(request(1000.0, inp=1, out=2))
        for i, t in _steps(b):
            if i == "digitize":
                assert "CHANnel1" in t and "CHANnel2" in t


# ----- FRA-ACQ-09 ------------------------------------------------------------------------
@pytest.mark.parametrize("f", [100.0, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8])
def test_fra_acq_09_plan_meets_cycles_and_points_per_cycle(f: float) -> None:
    from fra.instrument.sampling import NORMAL_POINTS

    plan = _plan(f)
    assert plan is not None
    assert plan.nSamples in NORMAL_POINTS and plan.nSamples <= PROVISIONAL_MEMORY_DEPTH
    assert plan.fs <= PROVISIONAL_SAMPLE_RATE_MAX * (1 + 1e-9)
    assert plan.nSamples * f / plan.fs >= PROVISIONAL_MIN_CYCLES * (1 - 1e-9)
    assert plan.fs / f >= PROVISIONAL_MIN_POINTS_PER_CYCLE * (1 - 1e-9)


@pytest.mark.parametrize(
    "f, over",
    [
        (2e8, {}),  # needs fs >= 2 GSa/s
        (1e3, {"min_cycles": 20, "min_points_per_cycle": 60, "memory_depth": 5000}),  # needs n >= 1200
        (1e3, {"memory_depth": 50}),  # smaller than the smallest record
        (1e3, {"min_cycles": None}),
        (1e3, {"min_points_per_cycle": None}),
        (1e3, {"sample_rate_max": None}),
        (1e3, {"memory_depth": None}),
    ],
)
def test_fra_acq_09_no_plan_when_the_rule_cannot_be_met_or_a_limit_is_unset(f, over) -> None:  # type: ignore[no-untyped-def]
    assert _plan(f, **over) is None


def test_fra_acq_09_sim_run_uses_the_planned_timebase_and_points() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        point, fault = make_acquisition(b.link).acquire(request(1000.0))
        assert fault is None and point is not None
        n = int(numbers_after(b.log(), ":WAVeform:POINts ")[-1])
        tb = numbers_after(b.log(), ":TIMebase:SCALe ")[-1]
        fs = n / (10.0 * tb)  # the sim's record rate (10 divisions)
        assert n * 1000.0 / fs >= PROVISIONAL_MIN_CYCLES * (1 - 1e-6)
        assert fs / 1000.0 >= PROVISIONAL_MIN_POINTS_PER_CYCLE * (1 - 1e-6)


def test_fra_acq_09_refused_sampling_sends_no_acquisition_commands() -> None:
    with bench() as b:
        point, fault = make_acquisition(b.link).acquire(request(2e8))
        assert point is None
        assert fault is not None and fault.kind is AcquireFaultKind.samplingRefused
        assert b.ids() == []


@pytest.mark.parametrize("unset", ["minCycles", "minPointsPerCycle", "sampleRateMax", "memoryDepth"])
def test_fra_acq_09_unset_setting_refuses_the_point(unset: str) -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        base = len(b.sim.command_log)
        point, fault = make_acquisition(b.link, make_settings(**{unset: None})).acquire(request(1000.0))
        assert point is None
        assert fault is not None and fault.kind is AcquireFaultKind.samplingRefused
        assert acquire_ids(b.sim.command_ids[base:]) == []


# ----- FRA-ACQ-10 and -11 ----------------------------------------------------------------
def test_fra_acq_10_each_channel_uses_its_own_probe_ratio() -> None:
    """Input x1, output x10 (the sim's CH2 reads one tenth): gain and vout are restored."""
    with bench(probe_physical={2: 10.0}) as b:
        drive_stimulus(b.sim, 1000.0, 2.0)
        point, fault = make_acquisition(b.link).acquire(request(1000.0, out_probe=ProbeRatio.x10))
        gain, _ = expected_gain_phase(1000.0)
        assert fault is None and point is not None
        assert point.gainDb == pytest.approx(gain, abs=0.7)
        assert point.vinAmpl == pytest.approx(1.0, rel=0.1)
        assert point.voutAmpl == pytest.approx(10 ** (gain / 20.0), rel=0.1)


def test_fra_acq_10_x10_on_both_equals_x1_on_both() -> None:
    with bench() as b1:
        drive_stimulus(b1.sim, 1000.0, 2.0)
        ref, _ = make_acquisition(b1.link).acquire(request(1000.0))
    with bench(probe_physical={1: 10.0, 2: 10.0}) as b2:
        drive_stimulus(b2.sim, 1000.0, 2.0)
        p, fault = make_acquisition(b2.link).acquire(
            request(1000.0, in_probe=ProbeRatio.x10, out_probe=ProbeRatio.x10))
        assert fault is None and p is not None and ref is not None
        assert p.gainDb == pytest.approx(ref.gainDb, abs=0.7)
        assert p.vinAmpl == pytest.approx(ref.vinAmpl, rel=0.15)


def test_fra_acq_10_a_shared_ratio_would_be_20_db_wrong() -> None:
    """Declaring x1 on a channel that really is x10 shows the error (no hidden shared factor)."""
    with bench(probe_physical={2: 10.0}) as b:
        drive_stimulus(b.sim, 1000.0, 2.0)
        point, _ = make_acquisition(b.link).acquire(request(1000.0))  # both declared x1
        gain, _ = expected_gain_phase(1000.0)
        assert point is not None
        assert point.gainDb == pytest.approx(gain - 20.0, abs=1.0)


def test_fra_acq_11_absent_ratio_is_x1() -> None:
    from fra.instrument.probe import probe_factor

    assert probe_factor(None) == 1.0
    assert probe_factor(ProbeRatio.x1) == 1.0
    assert probe_factor(ProbeRatio.x10) == 10.0


def test_fra_acq_11_default_settings_give_x1_on_each_channel() -> None:
    from fra.instrument.probe import probe_factor

    s = make_settings()
    assert probe_factor(s.inputProbe) == 1.0 and probe_factor(s.outputProbe) == 1.0
