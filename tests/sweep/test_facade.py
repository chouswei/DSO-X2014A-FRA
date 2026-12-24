"""FRA-SWP-15 .. -19: the worker facade (``fra.sweep.SweepWorker``, a ``WorkerFacade``).

Desk text:
  FRA-SWP-15 ConfigWhileRunning: a SweepConfig that arrives while a sweep runs is refused (error event) and
             the running sweep is unchanged.
  FRA-SWP-16 StartUsesLastConfig: a start uses the last accepted SweepConfig; with none, the start is refused
             with an error event.
  FRA-SWP-17 WorkerHostPortViaConfig: the worker takes host and port only from the SweepConfig.
  FRA-SWP-18 EventsDrainAfterShutdown: statuses and points posted before shutdown can be drained after it;
             the last status holds outputStateUnknown.
  FRA-SWP-19 ShutdownReturnsResult: shutdown(timeout) returns True on a clean join, False when the thread did
             not end within the timeout (the off blackholed).
Mirrors the fake in tests/contracts/fake_worker.py.
"""
from __future__ import annotations

import socket
import time

from fra.contracts import LinkEventKind, SweepCommandCode, SweepStateName, WorkerFacade

from .helpers import cmd, make_settings, rig, sweep_api

ST = SweepStateName


def test_fra_swp_19_the_worker_is_a_worker_facade() -> None:
    with rig(start_worker=False) as r:
        assert isinstance(r.worker, WorkerFacade)


def test_fra_swp_15_a_config_during_a_sweep_is_refused_and_the_sweep_is_unchanged() -> None:
    with rig(settleTime=0.3) as r:
        r.connect()
        r.post(cmd(SweepCommandCode.requestStart))
        assert r.wait_for(lambda: r.sim.output_is_on())
        n = len(r.link_events)
        r.post(r.config(stopFrequency=50.0, pointsPerDecade=2))
        assert r.wait_for(lambda: any(e.kind is LinkEventKind.error for e in r.link_events[n:]))
        assert r.wait_state(ST.complete, timeout=60.0)
        assert [p.frequency for p in r.sink.points][-1] == 95.0
        assert len(r.sink.points) == 6


def test_fra_swp_15_a_config_while_ready_is_accepted_and_used() -> None:
    with rig() as r:
        r.connect()
        r.post(r.config(stopFrequency=50.0))
        r.start_and_wait()
        assert r.sink.points[-1].frequency == 50.0


def test_fra_swp_16_start_uses_the_last_accepted_config() -> None:
    with rig() as r:
        r.connect()
        r.post(r.config(stopFrequency=30.0))
        r.post(r.config(stopFrequency=50.0))
        r.start_and_wait()
        assert r.sink.points[-1].frequency == 50.0


def test_fra_swp_16_a_start_with_no_config_is_refused_with_an_error_event() -> None:
    with rig() as r:
        r.post(cmd(SweepCommandCode.requestStart))
        assert r.wait_for(lambda: any(e.kind is LinkEventKind.error for e in r.link_events))
        assert r.sim.command_log == []
        assert r.sink.points == []


def test_fra_swp_16_a_connect_with_no_config_is_refused_with_an_error_event() -> None:
    with rig() as r:
        r.post(cmd(SweepCommandCode.requestConnect))
        assert r.wait_for(lambda: any(e.kind is LinkEventKind.error for e in r.link_events))
        assert r.sim.command_log == []


def test_fra_swp_17_host_and_port_come_from_the_config_only() -> None:
    with rig() as r:
        # the worker was built with the sim's address in its settings; the config names another port
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            other = int(s.getsockname()[1])
        r.post(r.config(tcpPort=other), cmd(SweepCommandCode.requestConnect))
        assert r.wait_state(ST.failed)
        reqs = r.link.open_requests
        assert reqs[-1].tcpPort == other and reqs[-1].hostAddress == "127.0.0.1"
        n = len(r.statuses)
        r.post(r.config(), cmd(SweepCommandCode.requestConnect))
        assert r.wait_state(ST.ready, since=n)
        assert r.link.open_requests[-1].tcpPort == r.sim.port


def test_fra_swp_17_the_worker_builds_without_a_settings_address() -> None:
    api = sweep_api()
    w = api.SweepWorker(make_settings(None, host=None, tcpPort=None))
    assert isinstance(w, WorkerFacade)


def test_fra_swp_18_statuses_and_points_can_be_drained_after_shutdown() -> None:
    with rig() as r:
        r.connect()
        r.start_and_wait()
        assert r.worker.shutdown(timeout=20.0) is True
        r.pump()
        assert r.statuses[-1] is not None
        assert [p.frequency for p in r.drained_points] == [p.frequency for p in r.sink.points]
        assert len(r.drained_points) == 6


def test_fra_swp_18_the_last_status_after_shutdown_holds_output_state_unknown() -> None:
    with rig(settleTime=1.0) as r:
        r.connect()
        r.post(cmd(SweepCommandCode.requestStart))
        assert r.wait_for(lambda: r.sim.output_is_on())
        r.sim.inject_delay("wgenOutputSet", 1.5, times=1)  # > commandTimeout: the late reply times out
        r.worker.shutdown(timeout=30.0)
        r.pump()
        assert r.statuses[-1].outputStateUnknown


def test_fra_swp_18_status_changes_are_queued_one_by_one() -> None:
    with rig() as r:
        r.connect()
        r.start_and_wait()
        for a, b in zip(r.statuses, r.statuses[1:], strict=False):
            assert a != b  # every queued status differs from the one before


def test_fra_swp_19_shutdown_returns_true_on_a_clean_join() -> None:
    with rig() as r:
        r.connect()
        t0 = time.monotonic()
        assert r.worker.shutdown(timeout=20.0) is True
        assert time.monotonic() - t0 < 10.0


def test_fra_swp_19_shutdown_returns_true_when_never_connected() -> None:
    with rig() as r:
        assert r.worker.shutdown(timeout=5.0) is True


def test_fra_swp_19_shutdown_returns_false_when_the_thread_does_not_end_in_time() -> None:
    with rig(settleTime=1.0, commandTimeout=3.0, safeStopBound=3.0) as r:
        r.connect()
        r.post(cmd(SweepCommandCode.requestStart))
        assert r.wait_for(lambda: r.sim.output_is_on())
        r.sim.inject_delay("wgenOutputSet", 2.5, times=1)  # the off takes 2.5 s, below its own bound
        assert r.worker.shutdown(timeout=0.2) is False
        assert r.worker.shutdown(timeout=20.0) is True  # a second call joins it


def test_fra_swp_19_shutdown_can_be_called_twice() -> None:
    with rig() as r:
        r.connect()
        assert r.worker.shutdown(timeout=20.0) is True
        assert r.worker.shutdown(timeout=5.0) is True


def test_fra_swp_17_the_connected_event_carries_the_identification_and_scpi_errors_arrive_intact() -> None:
    with rig() as r:
        r.connect()
        assert any(e.kind is LinkEventKind.connected and e.identification for e in r.link_events)
        r.sim.inject_error("wgenFrequencySet", code=-113, message="Undefined header", times=1)
        r.start_and_wait(ST.failed)
        errors = [e for e in r.link_events if e.kind is LinkEventKind.error]
        assert errors and "Undefined header" in (errors[0].detail or "")
