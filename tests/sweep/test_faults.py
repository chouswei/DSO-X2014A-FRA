"""FRA-SWP-08 (PointWatchdog) and FRA-SWP-09 (FaultResponse): the fail table and its behaviour.

Desk text:
  FRA-SWP-08 "The sweep engine shall raise PointTimedOut when a point takes longer than the point timeout";
             Verify PointWatchdog: the sim stops replying mid-point; PointTimedOut is raised, output goes off.
  FRA-SWP-09 "The sweep engine shall respond to each fault as the fail table says." Verify FaultResponse:
             inject each fail-table fault; observe the response and outputOffFirst.

  fault                    response          outputOffFirst
  startRefused             stayAndRefuse     false
  connectFailed            goToFailedState   false
  linkError                stopAndOutputOff  true
  instrumentDisconnected   stopAndOutputOff  true
  acquisitionFailed        retryPoint        false
  clipping                 reportOnly        false
  samplingRefused          reportOnly        false
  retryLimitReached        stopAndOutputOff  true
  commandTimeout           stopAndOutputOff  true
  pointTimeout             stopAndOutputOff  true

Keeper rules pinned here: the engine owns the retry of acquisitionFailed up to retryLimit, then
retryLimitReached; acquire() makes one attempt; a retry keeps the output on.
"""
from __future__ import annotations

import socket

import pytest

from fra.contracts import (
    AcquireRequest,
    LinkEventKind,
    SweepCommandCode,
    SweepFault,
    SweepStateName,
)

from .helpers import OFF_TEXT, ON_TEXT, cmd, rig, sweep_api

ST = SweepStateName
F = SweepFault

# (response name, outputOffFirst) per fault, from the desk fail table.
TABLE = {
    F.startRefused: ("stayAndRefuse", False),
    F.connectFailed: ("goToFailedState", False),
    F.linkError: ("stopAndOutputOff", True),
    F.instrumentDisconnected: ("stopAndOutputOff", True),
    F.acquisitionFailed: ("retryPoint", False),
    F.clipping: ("reportOnly", False),
    F.samplingRefused: ("reportOnly", False),
    F.retryLimitReached: ("stopAndOutputOff", True),
    F.commandTimeout: ("stopAndOutputOff", True),
    F.pointTimeout: ("stopAndOutputOff", True),
}


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# ----- the table itself ----------------------------------------------------------------------


def test_fra_swp_09_the_response_enum_has_the_desk_members() -> None:
    names = {m.name for m in sweep_api().SweepResponse}
    assert names == {"goToFailedState", "stopAndOutputOff", "retryPoint", "reportOnly", "stayAndRefuse"}


def test_fra_swp_09_the_fail_table_has_one_row_per_fault() -> None:
    table = sweep_api().FAIL_TABLE
    assert set(table) == set(SweepFault)


@pytest.mark.parametrize("fault", list(TABLE))
def test_fra_swp_09_each_fail_table_row_matches_the_desk(fault: SweepFault) -> None:
    mode = sweep_api().FAIL_TABLE[fault]
    response, off_first = TABLE[fault]
    assert mode.fault is fault
    assert mode.response.name == response
    assert mode.outputOffFirst is off_first


# ----- behaviour per fault -------------------------------------------------------------------


def test_fra_swp_09_start_refused_stays_in_ready_and_does_not_switch_anything_off() -> None:
    with rig() as r:
        r.connect()
        mark = r.mark()
        n = len(r.statuses)
        r.post(r.config(wavegenSineMin=11.0), cmd(SweepCommandCode.requestStart))
        assert r.wait_for(lambda: any(s.lastFault is F.startRefused for s in r.statuses[n:]))
        assert r.last is not None and r.last.stateName is ST.ready
        assert r.texts_since(mark) == []  # stayAndRefuse, outputOffFirst false: no command at all


def test_fra_swp_09_connect_failed_goes_to_failed_with_no_command() -> None:
    with rig(tcpPort=_closed_port()) as r:
        mark = r.mark()
        r.post(r.config(), cmd(SweepCommandCode.requestConnect))
        assert r.wait_state(ST.failed)
        assert r.last is not None and r.last.lastFault is F.connectFailed
        assert r.sim.command_log[mark:] == []
        assert any(e.kind is LinkEventKind.failed for e in r.link_events)


def test_fra_swp_09_link_error_stops_and_switches_the_output_off_first() -> None:
    with rig() as r:
        r.connect()
        r.sim.inject_error("wgenFrequencySet", code=-200, message="Execution error", times=1)
        mark = r.mark()
        r.start_and_wait(ST.failed)
        assert r.last is not None and r.last.lastFault is F.linkError
        assert r.texts_since(mark)[-1] == OFF_TEXT or OFF_TEXT in r.texts_since(mark)
        assert not r.sim.output_is_on()
        err = [e for e in r.link_events if e.kind is LinkEventKind.error]
        assert err and "Execution error" in (err[0].detail or "")


def test_fra_swp_09_instrument_disconnected_stops_and_tries_the_off_best_effort() -> None:
    with rig() as r:
        r.connect()
        r.sim.inject_drop_connection("wgenFrequencySet", times=1)
        r.start_and_wait(ST.failed)
        assert r.last is not None
        assert r.last.lastFault is F.instrumentDisconnected
        assert r.last.outputStateUnknown
        assert any(e.kind is LinkEventKind.lost for e in r.link_events)


def test_fra_swp_09_acquisition_failed_is_retried_then_the_sweep_goes_on() -> None:
    def script(i: int, _req: AcquireRequest) -> str | None:
        return "fail" if i in (2, 3) else None  # point 2 fails twice

    with rig(script=script) as r:  # retryLimit 2 (provisional): two retries are allowed
        r.connect()
        mark = r.mark()
        r.start_and_wait()
        assert len(r.sink.points) == 6
        assert len(r.acquirer.calls) == 8
        assert all(c.output_on for c in r.acquirer.calls)  # outputOffFirst false: output stays on
        texts = r.texts_since(mark)
        assert texts.count(ON_TEXT) >= 1
        assert OFF_TEXT not in texts[: len(texts) - 1]  # no off before the sweep ends
        assert r.last is not None and r.last.lastFault is None


def test_fra_swp_09_retry_limit_reached_stops_and_switches_the_output_off_first() -> None:
    with rig(script=lambda i, _r: "fail" if i >= 1 else None) as r:  # point 1 never succeeds
        r.connect()
        r.start_and_wait(ST.failed)
        assert r.last is not None and r.last.lastFault is F.retryLimitReached
        assert len(r.acquirer.calls) == 1 + 1 + r.settings.retryLimit  # point 0, then first try + retries
        assert all(c.output_on for c in r.acquirer.calls)  # retries keep the output on
        assert not r.sim.output_is_on()
        assert len(r.sink.points) == 1


def test_fra_swp_09_the_retry_limit_is_the_setting_not_a_constant() -> None:
    with rig(script=lambda i, _r: "fail" if i >= 0 else None, retryLimit=0) as r:
        r.connect()
        r.start_and_wait(ST.failed)
        assert r.last is not None and r.last.lastFault is F.retryLimitReached
        assert len(r.acquirer.calls) == 1  # no retry at all
    with rig(script=lambda i, _r: "fail" if i >= 0 else None, retryLimit=4) as r:
        r.connect()
        r.start_and_wait(ST.failed)
        assert len(r.acquirer.calls) == 5


def test_fra_swp_09_clipping_is_reported_and_the_sweep_goes_on() -> None:
    with rig(script=lambda i, _r: "clip" if i == 2 else None) as r:
        r.connect()
        r.start_and_wait()
        assert len(r.sink.points) == 6
        assert r.sink.points[2].clipped
        assert any(s.lastWarning is not None for s in r.statuses)
        assert all(c.output_on for c in r.acquirer.calls)
        assert r.last is not None and r.last.lastFault is None


def test_fra_swp_09_sampling_refused_is_reported_and_the_sweep_goes_on() -> None:
    with rig(script=lambda i, _r: "sampling" if i == 3 else None) as r:
        r.connect()
        r.start_and_wait()
        assert any(s.lastWarning is not None for s in r.statuses)
        assert r.statuses[-1].stateName is ST.complete
        assert len(r.acquirer.calls) == 6  # a refused sampling is not retried


def test_fra_swp_09_command_timeout_stops_and_switches_the_output_off_first() -> None:
    with rig() as r:
        r.connect()
        # The late reply to the output-on command times out after the output is on, so the off that
        # follows is a real off command (not a vacuous "already off").
        r.sim.inject_delay("wgenOutputSet", 1.5, times=1)  # > commandTimeout: the late reply times out
        mark = r.mark()
        r.start_and_wait(ST.failed)
        assert r.last is not None and r.last.lastFault is F.commandTimeout
        assert any(e.kind is LinkEventKind.timedOut for e in r.link_events)
        assert r.wait_for(lambda: not r.sim.output_is_on())
        texts = r.texts_since(mark)
        assert ON_TEXT in texts, texts
        assert texts[-1] == OFF_TEXT, texts  # the off follows the on, as the last command


# ----- FRA-SWP-08 ----------------------------------------------------------------------------


def test_fra_swp_08_a_point_that_takes_too_long_raises_point_timed_out_and_the_output_goes_off() -> None:
    # Each WaveGen command stays below the command timeout, together they pass the point timeout.
    with rig(commandTimeout=0.5, pointTimeout=0.5) as r:
        r.connect()
        for cid in ("wgenFrequencySet", "wgenFrequencyQuery", "wgenOutputSet"):
            r.sim.inject_delay(cid, 0.3, times=1)
        r.start_and_wait(ST.failed)
        assert r.last is not None and r.last.lastFault is F.pointTimeout
        assert r.wait_for(lambda: not r.sim.output_is_on())
        assert not any(e.kind is LinkEventKind.timedOut for e in r.link_events)  # no command timed out


def test_fra_swp_08_a_slow_acquisition_past_the_point_timeout_is_a_point_timeout() -> None:
    with rig(script=lambda i, _r: "slow:0.8" if i == 1 else None, pointTimeout=0.5) as r:
        r.connect()
        r.start_and_wait(ST.failed)
        assert r.last is not None and r.last.lastFault is F.pointTimeout
        assert r.wait_for(lambda: not r.sim.output_is_on())


def test_fra_swp_08_a_point_within_the_timeout_is_not_a_fault() -> None:
    with rig(pointTimeout=5.0) as r:
        r.connect()
        r.start_and_wait()
        assert r.last is not None and r.last.lastFault is None
