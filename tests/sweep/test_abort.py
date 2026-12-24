"""FRA-SWP-10 (AbortBetweenCommands) and FRA-SWP-11 (ReconnectAfterFailure).

Desk text:
  FRA-SWP-10 "The sweep engine shall check the abort flag between SCPI commands and before each point."
             Verify AbortBetweenCommands: Stop is pressed in each sub-state; the sweep ends with output off.
             The abort flag is set at once from the posting thread (requestStop); no SCPI follows the abort
             except the off command.
  FRA-SWP-11 "... shall accept a new connect request after a failed connect." Verify ReconnectAfterFailure:
             an unreachable address, then a reachable sim; the second connect succeeds.
"""
from __future__ import annotations

import socket
import threading
import time
from typing import Any

from fra.contracts import LinkEventKind, SweepCommandCode, SweepFault, SweepStateName

from .helpers import OFF_TEXT, Rig, cmd, rig

ST = SweepStateName


def _stop_and_check(r: Rig, mark: int) -> None:
    n = len(r.statuses)
    r.post(cmd(SweepCommandCode.requestStop))
    assert r.wait_state(ST.ready, since=n, timeout=30.0)
    assert r.wait_for(lambda: not r.sim.output_is_on())
    texts = r.texts_since(mark)
    assert texts and texts[-1] == OFF_TEXT  # nothing after the off
    assert r.last is not None and r.last.lastFault is None
    assert not any(e.kind in (LinkEventKind.error, LinkEventKind.timedOut) for e in r.link_events)


def test_fra_swp_10_stop_while_settling() -> None:
    with rig(settleTime=2.0) as r:
        r.connect()
        mark = r.mark()
        r.post(cmd(SweepCommandCode.requestStart))
        assert r.wait_for(lambda: r.sim.output_is_on())
        time.sleep(0.2)
        t0 = time.monotonic()
        _stop_and_check(r, mark)
        assert time.monotonic() - t0 < 1.5  # the settle wait is abort-aware
        assert r.acquirer.calls == []


def test_fra_swp_10_stop_while_setting_the_frequency() -> None:
    with rig() as r:
        r.connect()
        r.sim.inject_delay("wgenFrequencySet", 0.3, times=1)
        mark = r.mark()
        r.post(cmd(SweepCommandCode.requestStart))
        assert r.wait_for(lambda: "wgenFrequencySet" in r.ids_since(mark))
        _stop_and_check(r, mark)
        assert r.acquirer.calls == []


def test_fra_swp_10_stop_while_acquiring() -> None:
    with rig(script=lambda i, _r: "slow:0.4" if i == 0 else None) as r:
        r.connect()
        mark = r.mark()
        r.post(cmd(SweepCommandCode.requestStart))
        assert r.wait_for(lambda: len(r.acquirer.calls) == 1)
        _stop_and_check(r, mark)
        assert len(r.acquirer.calls) == 1  # no point starts after the abort
        assert len(r.sink.points) <= 1


def test_fra_swp_10_stop_while_storing() -> None:
    with rig() as r:
        entered = threading.Event()
        release = threading.Event()

        def hook(_p: Any) -> None:
            entered.set()
            release.wait(10.0)

        r.sink.hook = hook
        r.connect()
        mark = r.mark()
        r.post(cmd(SweepCommandCode.requestStart))
        assert entered.wait(15.0)
        r.post(cmd(SweepCommandCode.requestStop))  # sets the abort flag at once, from this thread
        time.sleep(0.2)
        release.set()
        assert r.wait_state(ST.ready, timeout=30.0)
        assert r.wait_for(lambda: not r.sim.output_is_on())
        assert len(r.sink.points) == 1  # the point in hand is stored; no further point starts
        assert r.texts_since(mark)[-1] == OFF_TEXT


def test_fra_swp_10_the_abort_flag_is_checked_before_each_point() -> None:
    with rig() as r:
        r.connect()
        mark = r.mark()
        r.sink.hook = lambda p: r.post(cmd(SweepCommandCode.requestStop)) if len(r.sink.points) == 2 else None
        r.post(cmd(SweepCommandCode.requestStart))
        assert r.wait_state(ST.ready, since=1, timeout=30.0)
        assert len(r.sink.points) == 2
        assert r.ids_since(mark).count("wgenFrequencySet") == 2
        assert not r.sim.output_is_on()


def test_fra_swp_10_a_new_start_after_a_stop_runs_a_full_sweep() -> None:
    with rig(settleTime=1.0) as r:
        r.connect()
        r.post(cmd(SweepCommandCode.requestStart))
        assert r.wait_for(lambda: r.sim.output_is_on())
        n = len(r.statuses)
        r.post(cmd(SweepCommandCode.requestStop))
        assert r.wait_state(ST.ready, since=n, timeout=30.0)
        r.sink.points.clear()
        r.post(r.config(settleTime=0.0), cmd(SweepCommandCode.requestStart))
        assert r.wait_state(ST.complete, since=n, timeout=60.0)
        assert len(r.sink.points) == 6


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_fra_swp_11_a_connect_after_a_failed_connect_succeeds() -> None:
    with rig() as r:
        good_port = r.sim.port
        r.post(r.config(tcpPort=_closed_port()), cmd(SweepCommandCode.requestConnect))
        assert r.wait_state(ST.failed)
        assert r.last is not None and r.last.lastFault is SweepFault.connectFailed
        n = len(r.statuses)
        r.post(r.config(tcpPort=good_port), cmd(SweepCommandCode.requestConnect))
        assert r.wait_state(ST.ready, since=n)
        assert r.wait_event(LinkEventKind.connected)
        r.start_and_wait()
        assert len(r.sink.points) == 6


def test_fra_swp_11_a_reset_request_leaves_failed_and_a_connect_follows() -> None:
    with rig() as r:
        r.connect()
        r.sim.inject_error("wgenFrequencySet", times=1)
        r.start_and_wait(ST.failed)
        n = len(r.statuses)
        r.post(cmd(SweepCommandCode.requestReset))
        assert r.wait_for(lambda: r.last is not None and r.last.stateName is not ST.failed)
        assert r.last is not None
        if r.last.stateName is ST.idle:
            r.post(r.config(), cmd(SweepCommandCode.requestConnect))
            assert r.wait_state(ST.ready, since=n)
        r.start_and_wait()
        assert len(r.sink.points) >= 6


def test_fra_swp_11_a_connect_after_a_lost_link_succeeds() -> None:
    with rig() as r:
        r.connect()
        r.sim.inject_drop_connection("wgenFrequencySet", times=1)
        r.start_and_wait(ST.failed)
        assert r.wait_event(LinkEventKind.lost)
        n = len(r.statuses)
        r.post(r.config(), cmd(SweepCommandCode.requestConnect))
        assert r.wait_state(ST.ready, since=n)
        r.start_and_wait()
