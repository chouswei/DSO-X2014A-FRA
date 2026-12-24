"""FRA-SAFE-01, -04, -05, -07, -08 and FRA-SYS-04: SafeOff, the one output-off action.

Desk text:
  FRA-SAFE-01 "... shall switch the WaveGen output off when, during a sweep, the user stops the sweep, a link
              error occurs, the instrument disconnects, or the user disconnects." Verify OutputOffOnStop.
  FRA-SAFE-04 "... shall switch the WaveGen output off when it connects to the instrument, before any sweep."
  FRA-SAFE-05 "... shall switch the WaveGen output off when the PC software is closed."
  FRA-SAFE-07 "... shall report 'output state unknown' when the off command could not be delivered; when the
              safe-off command itself times out, it shall set outputStateUnknown and shall not raise
              CommandTimedOut or re-enter an exit action."
  FRA-SAFE-08 "... shall send the WaveGen off command within the safe-stop time of the trigger."
  FRA-SYS-04  "The PC shall leave the DSO-X 2014A in a safe state when a sweep ends for any reason."
  SafeOff (action def): through the worker queue ahead of any queued command; an in-flight command is not
  abandoned; the off command carries suppressTimeoutEvent; skipped when the link was never opened (a failed
  connect sends nothing and leaves outputStateUnknown unchanged); skipped when the output is already known
  off, so each exit sends at most one command; best effort on a dead link.
"""
from __future__ import annotations

import socket
import time

import pytest

from fra.contracts import LinkEventKind, SweepCommandCode, SweepFault, SweepStateName

from .helpers import OFF_TEXT, Rig, cmd, rig

ST = SweepStateName
SLOW = {"settleTime": 1.0}  # a long settle wait: a sweep stays in the settling sub-state


def _begin_sweep(r: Rig) -> int:
    """Connect, start, and wait until the WaveGen output is on. Returns the log mark before the start."""
    r.connect()
    mark = r.mark()
    r.post(cmd(SweepCommandCode.requestStart))
    assert r.wait_for(lambda: r.sim.output_is_on())
    return mark


def _off_count(r: Rig, mark: int) -> int:
    return r.texts_since(mark).count(OFF_TEXT)


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# ----- FRA-SAFE-04 -------------------------------------------------------------------------------


def test_fra_safe_04_connect_switches_a_running_output_off_before_anything_else() -> None:
    with rig(output_on_at_start=True) as r:
        assert r.sim.output_is_on()
        mark = r.mark()
        r.connect()
        entries = r.entries_since(mark)
        assert [i for i, _ in entries[:2]] == ["clearStatus", "wgenOutputSet"]
        assert entries[1][1] == OFF_TEXT
        assert not r.sim.output_is_on()
        assert r.last is not None and not r.last.outputStateUnknown


def test_fra_safe_04_the_connected_event_carries_the_identification() -> None:
    with rig() as r:
        r.connect()
        connected = [e for e in r.link_events if e.kind is LinkEventKind.connected]
        assert connected and connected[0].identification


def test_fra_safe_04_a_failed_connect_sends_nothing_and_leaves_output_state_unknown_unchanged() -> None:
    with rig(tcpPort=_closed_port()) as r:
        mark = r.mark()
        r.post(r.config(), cmd(SweepCommandCode.requestConnect))
        assert r.wait_state(ST.failed)
        assert r.sim.command_log[mark:] == []
        assert r.last is not None
        assert r.last.lastFault is SweepFault.connectFailed
        assert not r.last.outputStateUnknown
        r.post(cmd(SweepCommandCode.requestDisconnect))  # leaving a state of a link that never opened
        r.pump()
        assert r.sim.command_log[mark:] == []


# ----- FRA-SAFE-01 and FRA-SYS-04 ---------------------------------------------------------------


def test_fra_safe_01_stop_switches_the_output_off_and_returns_to_ready() -> None:
    with rig(**SLOW) as r:
        mark = _begin_sweep(r)
        n = len(r.statuses)
        r.post(cmd(SweepCommandCode.requestStop))
        assert r.wait_state(ST.ready, since=n)
        assert not r.sim.output_is_on()
        assert _off_count(r, mark) == 1
        assert not r.statuses[-1].outputStateUnknown


def test_fra_safe_01_a_link_error_switches_the_output_off() -> None:
    with rig(**SLOW) as r:
        _begin_sweep(r)
        r.sim.inject_error("wgenFrequencySet", times=1)
        n = len(r.statuses)
        assert r.wait_state(ST.failed, since=n, timeout=30.0)
        assert not r.sim.output_is_on()
        assert r.statuses[-1].lastFault is SweepFault.linkError
        assert any(e.kind is LinkEventKind.error and e.detail for e in r.link_events)


def test_fra_safe_01_an_instrument_disconnect_is_taken_from_link_events_and_reported() -> None:
    with rig(**SLOW) as r:
        _begin_sweep(r)
        r.sim.inject_drop_connection("wgenFrequencySet", times=1)
        n = len(r.statuses)
        assert r.wait_state(ST.failed, since=n, timeout=30.0)
        assert any(e.kind is LinkEventKind.lost for e in r.link_events)
        last = r.statuses[-1]
        assert last.lastFault is SweepFault.instrumentDisconnected
        assert last.outputStateUnknown  # the off could not be delivered on a dead link


def test_fra_safe_01_a_user_disconnect_switches_the_output_off_then_closes() -> None:
    with rig(**SLOW) as r:
        mark = _begin_sweep(r)
        n = len(r.statuses)
        r.post(cmd(SweepCommandCode.requestDisconnect))
        assert r.wait_state(ST.idle, since=n)
        assert not r.sim.output_is_on()
        assert r.ids_since(mark)[-1] == "wgenOutputSet"  # nothing after the off command
        assert _off_count(r, mark) == 1


def test_fra_safe_01_each_exit_sends_at_most_one_off_and_none_when_known_off() -> None:
    with rig() as r:
        r.connect()  # the connect sends the off (SAFE-04): the output is now known off
        mark = r.mark()
        r.post(cmd(SweepCommandCode.requestDisconnect))
        assert r.wait_state(ST.idle)
        assert _off_count(r, mark) == 0
        assert r.ids_since(mark) == []


@pytest.mark.parametrize("how", ["finished", "stop", "error", "disconnect"])
def test_fra_sys_04_the_output_is_off_after_each_way_a_sweep_ends(how: str) -> None:
    with rig(**(SLOW if how != "finished" else {})) as r:
        if how == "finished":
            r.connect()
            r.start_and_wait()
        else:
            _begin_sweep(r)
            n = len(r.statuses)
            if how == "stop":
                r.post(cmd(SweepCommandCode.requestStop))
                assert r.wait_state(ST.ready, since=n)
            elif how == "error":
                r.sim.inject_error("wgenFrequencySet", times=1)
                assert r.wait_state(ST.failed, since=n, timeout=30.0)
            else:
                r.post(cmd(SweepCommandCode.requestDisconnect))
                assert r.wait_state(ST.idle, since=n)
        assert not r.sim.output_is_on()
        assert not r.statuses[-1].outputStateUnknown


# ----- SafeOff rules -------------------------------------------------------------------------------


def test_fra_safe_01_safe_off_goes_ahead_of_commands_queued_behind_the_stop() -> None:
    with rig(**SLOW) as r:
        r.connect()
        r.post(cmd(SweepCommandCode.requestStart))
        assert r.wait_for(lambda: r.sim.output_is_on())
        mark = r.mark()
        r.post(cmd(SweepCommandCode.requestStop), r.config(), cmd(SweepCommandCode.requestStart))
        assert r.wait_for(lambda: "wgenFrequencySet" in r.ids_since(mark), timeout=30.0)
        ids = r.ids_since(mark)
        assert "wgenOutputSet" in ids
        assert ids.index("wgenOutputSet") < ids.index("wgenFrequencySet")
        assert r.texts_since(mark)[ids.index("wgenOutputSet")] == OFF_TEXT


def test_fra_safe_01_an_in_flight_command_is_not_abandoned_by_the_off() -> None:
    with rig() as r:
        r.connect()
        r.sim.inject_delay("wgenFrequencySet", 0.3, times=1)  # below the command timeout
        mark = r.mark()
        r.post(cmd(SweepCommandCode.requestStart))
        assert r.wait_for(lambda: "wgenFrequencySet" in r.ids_since(mark))
        n = len(r.statuses)
        r.post(cmd(SweepCommandCode.requestStop))
        assert r.wait_state(ST.ready, since=n)
        assert not any(e.kind in (LinkEventKind.timedOut, LinkEventKind.lost) for e in r.link_events)
        ids = r.ids_since(mark)
        assert ids.index("wgenFrequencySet") < len(ids) - 1 - ids[::-1].index("wgenOutputSet")
        assert not r.sim.output_is_on()


# ----- FRA-SAFE-05 -----------------------------------------------------------------------------------


def test_fra_safe_05_app_exit_before_any_connect_sends_nothing_and_joins() -> None:
    with rig() as r:
        assert r.worker.shutdown(timeout=10.0) is True
        assert r.sim.command_log == []


def test_fra_safe_05_app_exit_in_ready_leaves_the_output_off_and_joins() -> None:
    with rig() as r:
        r.connect()
        assert r.stop_worker() is True
        assert not r.sim.output_is_on()


def test_fra_safe_05_app_exit_while_sweeping_switches_the_output_off() -> None:
    with rig(**SLOW) as r:
        _begin_sweep(r)
        assert r.stop_worker() is True
        assert not r.sim.output_is_on()
        assert r.statuses and not r.statuses[-1].outputStateUnknown


def test_fra_safe_05_app_exit_in_complete_leaves_the_output_off() -> None:
    with rig() as r:
        r.connect()
        r.start_and_wait()
        assert r.stop_worker() is True
        assert not r.sim.output_is_on()


def test_fra_safe_05_app_exit_command_is_the_same_as_shutdown() -> None:
    with rig(**SLOW) as r:
        _begin_sweep(r)
        r.post(cmd(SweepCommandCode.requestAppExit))
        assert r.wait_for(lambda: not r.sim.output_is_on())
        assert r.worker.shutdown(timeout=10.0) is True


# ----- FRA-SAFE-07 -----------------------------------------------------------------------------------


def test_fra_safe_07_an_off_that_gets_no_answer_sets_output_unknown_and_raises_no_timeout() -> None:
    with rig(**SLOW) as r:
        mark = _begin_sweep(r)
        r.sim.inject_delay("wgenOutputSet", 1.5, times=1)  # > commandTimeout: the late reply times out
        n = len(r.statuses)
        r.post(cmd(SweepCommandCode.requestStop))
        assert r.wait_for(lambda: any(s.outputStateUnknown for s in r.statuses[n:]), timeout=30.0)
        time.sleep(1.0)  # a CommandTimedOut or a second exit action would show by now
        r.pump()
        assert not any(e.kind is LinkEventKind.timedOut for e in r.link_events)
        assert not any(s.lastFault is SweepFault.commandTimeout for s in r.statuses)
        assert _off_count(r, mark) == 1  # one send per exit: no re-entry of an exit action


def test_fra_safe_07_an_off_whose_socket_drops_before_the_answer_sets_output_unknown() -> None:
    with rig(**SLOW) as r:
        mark = _begin_sweep(r)
        r.sim.inject_drop_connection("wgenOutputSet", times=1)
        n = len(r.statuses)
        r.post(cmd(SweepCommandCode.requestStop))
        assert r.wait_for(lambda: any(s.outputStateUnknown for s in r.statuses[n:]), timeout=30.0)
        time.sleep(0.5)
        r.pump()
        assert _off_count(r, mark) == 1


def test_fra_safe_07_the_last_status_keeps_the_flag_after_shutdown() -> None:
    with rig(**SLOW) as r:
        _begin_sweep(r)
        r.sim.inject_delay("wgenOutputSet", 1.5, times=1)  # > commandTimeout: the late reply times out
        r.post(cmd(SweepCommandCode.requestAppExit))
        assert r.worker.shutdown(timeout=30.0) is True
        r.pump()
        assert r.statuses[-1].outputStateUnknown


# ----- FRA-SAFE-08 -----------------------------------------------------------------------------------


def test_fra_safe_08_the_off_arrives_within_the_safe_stop_time_of_a_stop() -> None:
    with rig(**SLOW) as r:
        _begin_sweep(r)
        bound = r.settings.safeStopBound
        assert bound is not None
        t0 = time.perf_counter()
        r.post(cmd(SweepCommandCode.requestStop))
        while r.sim.output_is_on():
            assert time.perf_counter() - t0 <= bound, "the output was still on after the safe-stop time"
            time.sleep(0.002)


def test_fra_safe_08_the_off_arrives_within_the_safe_stop_time_of_a_link_error() -> None:
    with rig(**SLOW) as r:
        _begin_sweep(r)
        bound = r.settings.safeStopBound
        assert bound is not None
        r.sim.inject_error("wgenFrequencySet", times=1)
        r.post(cmd(SweepCommandCode.requestStop))  # next point only starts after the 1 s settle
        t0 = time.perf_counter()
        while r.sim.output_is_on():
            assert time.perf_counter() - t0 <= bound
            time.sleep(0.002)
