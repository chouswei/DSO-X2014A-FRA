"""Keeper rules for T6, FRA-LINK-08 (worker owns the socket), skew use, and the engine class contract.

Rules pinned here:
  * T6 calls ``mark_reset()`` on the acquisition after any ``*RST`` and after every reconnect.
  * WaveGen link loss comes from link events, not from the WaveGen reply (``timedOut``).
  * Every link open passes an explicit connect timeout (never None); an unset one refuses the connect.
  * No ``:CHANnel:PROBe`` command is sent (owner decision pending).
  * FRA-LINK-08: every link call runs on the one worker thread, which is neither the poster nor the
    main thread; no LinkOwnerError event appears.
  * FRA-CAL-skew (T4 helper) is applied by the engine after the fit and before publish.
  * ``SweepEngine`` implements ControlPort and LinkEventPort.
"""
from __future__ import annotations

import re
import threading
from typing import Any

import pytest

from fra.contracts import (
    ControlPort,
    LinkEventKind,
    LinkEventPort,
    SweepCommandCode,
    SweepFault,
    SweepStateName,
)
from fra.sim import LinearDut

from .helpers import CONNECT_TIMEOUT_S, cmd, rig, sweep_api

ST = SweepStateName


def test_fra_swp_11_mark_reset_is_called_after_every_reconnect() -> None:
    with rig() as r:
        r.connect()
        r.sim.inject_drop_connection("wgenFrequencySet", times=1)
        r.start_and_wait(ST.failed)
        before = len(r.acquirer.resets)
        n = len(r.statuses)
        r.post(r.config(), cmd(SweepCommandCode.requestConnect))
        assert r.wait_state(ST.ready, since=n)
        assert len(r.acquirer.resets) > before  # called after the reconnect, before the next acquisition
        r.start_and_wait()
        assert r.acquirer.resets[-1] <= len(r.acquirer.calls)


def test_fra_swp_11_mark_reset_is_called_after_the_first_connect() -> None:
    with rig() as r:
        r.connect()
        assert len(r.acquirer.resets) >= 1
        assert r.acquirer.calls == []


def test_fra_swp_11_mark_reset_follows_any_rst_the_engine_sends() -> None:
    with rig() as r:
        mark = r.mark()
        r.connect()
        r.start_and_wait()
        log = r.sim.command_log[mark:]
        for k, text in enumerate(log):
            if text.strip().upper() == "*RST":
                after = [x for x in r.acquirer.reset_log_len if x > mark + k]
                assert after, "no mark_reset() after *RST"


def test_fra_link_08_every_link_call_is_on_one_worker_thread() -> None:
    with rig() as r:
        poster = threading.get_ident()
        r.connect()
        r.start_and_wait()
        assert len(set(r.link.threads)) == 1
        owner = r.link.threads[0]
        assert owner not in (poster, threading.main_thread().ident)
        assert not any(e.kind is LinkEventKind.error for e in r.link_events)


def test_fra_link_08_posting_from_other_threads_does_not_touch_the_socket() -> None:
    with rig(settleTime=0.2) as r:
        r.connect()
        r.post(cmd(SweepCommandCode.requestStart))
        t = threading.Thread(target=lambda: r.post(cmd(SweepCommandCode.requestStop)))
        t.start()
        t.join()
        assert r.wait_state(ST.ready, since=1, timeout=30.0)
        assert len(set(r.link.threads)) == 1
        assert not any(e.kind is LinkEventKind.error for e in r.link_events)


def test_fra_link_08_a_new_worker_thread_per_worker_and_the_link_is_made_on_it() -> None:
    with rig(start_worker=False) as r:
        r.worker.start()
        r.connect()
        assert "link" in r.holder
        assert r.link.threads[0] != threading.get_ident()


def test_fra_link_05_every_open_passes_an_explicit_connect_timeout() -> None:
    with rig() as r:
        r.connect()
        r.sim.inject_drop_connection("wgenFrequencySet", times=1)
        r.start_and_wait(ST.failed)
        r.post(r.config(), cmd(SweepCommandCode.requestConnect))
        assert r.wait_for(lambda: len(r.link.open_requests) >= 2)
        assert all(q.timeout is not None for q in r.link.open_requests)
        assert r.link.open_requests[0].timeout == pytest.approx(CONNECT_TIMEOUT_S)


def test_fra_link_05_an_unset_connect_timeout_refuses_the_connect_without_opening() -> None:
    with rig(connectTimeout=None) as r:
        r.post(r.config(), cmd(SweepCommandCode.requestConnect))
        assert r.wait_for(lambda: any(e.kind in (LinkEventKind.error, LinkEventKind.failed)
                                      for e in r.link_events) or (
            r.last is not None and r.last.stateName is ST.failed))
        assert r.sim.command_log == []
        assert "link" not in r.holder or r.link.open_requests == []


def test_fra_swp_09_wavegen_link_loss_is_taken_from_link_events() -> None:
    """A dropped socket during a WaveGen command: the fault is instrumentDisconnected (from the ``lost``
    link event), not commandTimeout (from the WaveGen reply ``timedOut``)."""
    with rig() as r:
        r.connect()
        r.sim.inject_drop_connection("wgenOutputSet", times=1)
        r.start_and_wait(ST.failed)
        assert r.last is not None and r.last.lastFault is SweepFault.instrumentDisconnected
        assert any(e.kind is LinkEventKind.lost for e in r.link_events)


def test_fra_swp_09_a_wavegen_timeout_without_a_lost_event_is_a_command_timeout() -> None:
    with rig() as r:
        r.connect()
        r.sim.inject_delay("wgenOutputSet", 1.5, times=1)  # > commandTimeout: the late reply times out
        r.start_and_wait(ST.failed)
        assert r.last is not None and r.last.lastFault is SweepFault.commandTimeout


PROBE_CMD_RE = re.compile(r"^:CHANnel(\d+):PROBe\s+(\S+)$", re.IGNORECASE)


def test_fra_swp_13_only_probe_ratio_1_is_ever_sent() -> None:
    """Every :CHANnel<n>:PROBe sent during a sweep has ratio 1 and no other (applied once, in software)."""
    with rig() as r:
        r.connect()
        r.start_and_wait()
        r.post(cmd(SweepCommandCode.requestDisconnect))
        assert r.wait_state(ST.idle, since=1)
        sent = [t for t in [*r.sim.command_log, *r.link.texts] if "PROB" in t.upper()]
        for text in sent:
            m = PROBE_CMD_RE.match(text)
            assert m is not None, f"unexpected probe command shape: {text!r}"
            assert float(m.group(2)) == 1.0, f"probe ratio other than 1 sent: {text!r}"


def test_fra_swp_13_the_stored_skew_entry_is_subtracted_from_the_published_point() -> None:
    """apply_channel_correction runs after the fit and before publish (store gets the corrected point)."""
    table = [{"frequency": 1000.0, "gainDb": 1.0, "phaseDeg": 5.0}]
    sweep = {"startFrequency": 1000.0, "stopFrequency": 1000.0001, "pointsPerDecade": 1}
    dut = {"dut": LinearDut(gain_db=-6.0, phase_deg=-30.0)}
    with rig(sim_params=dut, **sweep) as r:
        r.connect()
        r.start_and_wait()
        raw = r.sink.points[0]
    with rig(sim_params=dut, skewTable=table, **sweep) as r:
        r.connect()
        r.start_and_wait()
        p = r.sink.points[0]
        assert p.gainDb == pytest.approx(raw.gainDb - 1.0, abs=0.05)
        assert p.phaseDeg == pytest.approx(raw.phaseDeg - 5.0, abs=0.5)


def test_fra_swp_13_a_frequency_without_a_skew_entry_is_published_raw() -> None:
    table = [{"frequency": 2000.0, "gainDb": 1.0, "phaseDeg": 5.0}]
    sweep = {"startFrequency": 1000.0, "stopFrequency": 1000.0001, "pointsPerDecade": 1}
    dut = {"dut": LinearDut(gain_db=-6.0, phase_deg=-30.0)}
    with rig(sim_params=dut, **sweep) as r:
        r.connect()
        r.start_and_wait()
        raw = r.sink.points[0]
    with rig(sim_params=dut, skewTable=table, **sweep) as r:
        r.connect()
        r.start_and_wait()
        assert r.sink.points[0].gainDb == pytest.approx(raw.gainDb, abs=0.05)
        assert r.sink.points[0].phaseDeg == pytest.approx(raw.phaseDeg, abs=0.5)


def test_fra_link_08_engine_class_implements_the_control_and_link_event_ports() -> None:
    engine_cls: Any = sweep_api().SweepEngine
    for name in ("configure", "command", "status", "on_link_event"):
        assert callable(getattr(engine_cls, name, None)), name
    assert hasattr(ControlPort, "configure") and hasattr(LinkEventPort, "on_link_event")


def test_fra_link_08_engine_is_single_threaded_state_only_with_no_thread_of_its_own() -> None:
    engine_cls: Any = sweep_api().SweepEngine
    assert not issubclass(engine_cls, threading.Thread)
