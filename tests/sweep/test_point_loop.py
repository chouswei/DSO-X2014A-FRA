"""FRA-SWP-04, -05, -13: the point loop (``SweepWorker`` over the simulator).

Desk text:
  FRA-SWP-04 "The sweep engine shall wait the settle time given by the user at each point before it acquires."
             Verify SettleTime: the logged wait before each acquisition is at least the settle time.
  FRA-SWP-05 "... shall request, at each point, the number of averages given by the user in one acquisition
             request; the acquisition loops the averages ... and returns one averaged point." The phasor
             averaging itself is in T5 (acquisition); here: one request per point carrying the averages.
  FRA-SWP-13 (SweepPointPlan) per point, in this order: set the frequency (read back the actual frequency),
             SetOutput(on) if the output is off, wait settleTime, AcquirePoint (one request), store,
             publish. A retry repeats only the acquisition. Verify PointOrder: the logged command order
             equals the plan, with an injected AcquisitionFailed.
"""
from __future__ import annotations

import time

import pytest

from fra.contracts import AcquireRequest, SweepCommandCode, SweepStateName
from fra.sim import LinearDut

from .helpers import ACQUIRE_IDS, OFF_TEXT, ON_TEXT, cmd, rig

FREQ_OFFSET_HZ = 0.25  # the simulated WaveGen rounds every set frequency by this much (FRA-STIM-08)


def _points_of_ids(ids: list[str | None]) -> list[list[str | None]]:
    """Split the logged ids at each frequency setting: one chunk per point."""
    chunks: list[list[str | None]] = []
    for i in ids:
        if i == "wgenFrequencySet":
            chunks.append([])
        if chunks:
            chunks[-1].append(i)
    return chunks


def test_fra_swp_13_command_order_per_point() -> None:
    with rig(sim_params={"freq_offset_hz": FREQ_OFFSET_HZ}) as r:
        r.connect()
        mark = r.mark()
        r.start_and_wait()
        chunks = _points_of_ids(r.ids_since(mark))
        assert len(chunks) == len(r.sink.points) == 6
        for chunk in chunks:
            assert "wgenFrequencyQuery" in chunk  # the actual frequency is read back
            read_back = chunk.index("wgenFrequencyQuery")
            out_on = [k for k, i in enumerate(chunk) if i == "wgenOutputSet"]
            acquire = [k for k, i in enumerate(chunk) if i in ACQUIRE_IDS]
            assert chunk.index("wgenFrequencySet") < read_back < out_on[0] < acquire[0]
            assert len(acquire) == 1  # one acquisition request per point, one attempt


def test_fra_swp_13_output_is_turned_on_before_the_first_acquisition_and_not_off_between_points() -> None:
    with rig() as r:
        r.connect()
        mark = r.mark()
        r.start_and_wait()
        texts = r.texts_since(mark)
        first_acquire = next(k for k, i in enumerate(r.ids_since(mark)) if i in ACQUIRE_IDS)
        assert ON_TEXT in texts[:first_acquire]
        sweep_part = texts[: len(texts) - 1 - texts[::-1].index(OFF_TEXT)]
        assert OFF_TEXT not in sweep_part  # the output goes off once, when the sweep ends
        assert all(c.output_on for c in r.acquirer.calls)


def test_fra_swp_13_actual_frequency_is_passed_to_the_acquisition_and_stored_in_the_point() -> None:
    with rig(sim_params={"freq_offset_hz": FREQ_OFFSET_HZ}) as r:
        r.connect()
        r.start_and_wait()
        r.pump()
        assert len(r.acquirer.calls) == len(r.sink.points) == 6
        for call, point in zip(r.acquirer.calls, r.sink.points, strict=True):
            assert call.request.actualFrequency == pytest.approx(call.request.frequency + FREQ_OFFSET_HZ)
            assert point.frequency == pytest.approx(call.request.frequency)
            assert point.actualFrequency == pytest.approx(call.request.frequency + FREQ_OFFSET_HZ)


def test_fra_swp_13_points_are_stored_then_published_in_order_with_progress() -> None:
    with rig() as r:
        r.connect()
        r.start_and_wait()
        r.pump()
        assert [p.frequency for p in r.drained_points] == [p.frequency for p in r.sink.points]
        indexes = [s.pointIndex for s in r.statuses if s.stateName is SweepStateName.sweeping
                   and s.pointIndex is not None]
        assert indexes == sorted(indexes)
        assert all(s.pointCount == 6 for s in r.statuses if s.pointCount is not None)
        assert r.statuses[-1].stateName is SweepStateName.complete
        assert not r.statuses[-1].outputStateUnknown


def test_fra_swp_13_retry_repeats_only_the_acquisition() -> None:
    def script(i: int, _req: AcquireRequest) -> str | None:
        return "fail" if i in (1, 2) else None  # point 1 fails twice, then succeeds (two retries)

    with rig(script=script) as r:
        r.connect()
        mark = r.mark()
        r.start_and_wait()
        ids = r.ids_since(mark)
        assert ids.count("wgenFrequencySet") == 6  # no second frequency set for the retried point
        assert len(r.acquirer.calls) == 8  # 6 points + 2 retries
        freqs = [c.request.frequency for c in r.acquirer.calls]
        assert freqs[1] == freqs[2] == freqs[3]
        assert len(r.sink.points) == 6
        assert all(c.output_on for c in r.acquirer.calls)  # a retry keeps the output on


def test_fra_swp_04_the_wait_before_each_acquisition_is_at_least_the_settle_time() -> None:
    settle = 0.05
    with rig(settle_wait=lambda _s: None, settleTime=settle) as r:
        r.connect()
        r.start_and_wait()
        waited = 0.0
        acquires = 0
        for kind, value in r.timeline:
            if kind == "settle":
                waited += value
            else:
                assert waited >= settle - 1e-12, f"acquire {int(value)} after only {waited} s of settle"
                waited = 0.0
                acquires += 1
        assert acquires == 6


def test_fra_swp_04_a_real_settle_takes_the_time() -> None:
    settle = 0.2
    with rig(settleTime=settle, startFrequency=1000.0, stopFrequency=2000.0, pointsPerDecade=3) as r:
        r.connect()
        t0 = time.monotonic()
        r.start_and_wait()
        n = len(r.sink.points)
        assert n >= 2
        assert time.monotonic() - t0 >= n * settle * 0.95


@pytest.mark.parametrize("averages", [1, 4])
def test_fra_swp_05_one_acquisition_request_per_point_carries_the_averages(averages: int) -> None:
    with rig(averages=averages) as r:
        r.connect()
        r.start_and_wait()
        assert len(r.acquirer.calls) == 6
        assert all(c.request.averages == averages for c in r.acquirer.calls)
        assert all(c.request.inputChannel == 1 and c.request.outputChannel == 2 for c in r.acquirer.calls)


def test_fra_swp_05_the_engine_does_not_average_itself() -> None:
    """The point the acquisition returns is published as it is: no gain or phase is recomputed."""
    with rig(sim_params={"dut": LinearDut(gain_db=-6.0, phase_deg=-30.0)}, averages=3) as r:
        r.connect()
        r.start_and_wait()
        r.pump()
        for p in r.sink.points:
            assert p.gainDb == pytest.approx(-6.0, abs=0.5)
            assert p.phaseDeg == pytest.approx(-30.0, abs=5.0)
        r.post(cmd(SweepCommandCode.requestAppExit))
