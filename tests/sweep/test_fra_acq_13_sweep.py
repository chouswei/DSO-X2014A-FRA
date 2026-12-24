"""FRA-ACQ-13 ScopeProbeHold (PROBE-1), sweep level. Red first.

Desk text: LinkOpenSequence (DsoX2014AScope.sysml): "*CLS at link open ... Then *IDN? ... Then the
probe hold (FRA-ACQ-13): chanProbe = 1 on both channels in use ... The same step is repeated after any
reset (*RST, ResetRequested, reconnect), before the first acquisition."  first sendClear then
readIdentity; first readIdentity then holdProbeRatio.

API THE PERFORMER MUST ADD (src only; no contract and no sim change):
* ``ScopeAcquisition`` sends the probe hold before the first acquisition after every
  ``mark_reset()`` (see tests/instrument/test_fra_acq_13.py).
* ``SweepEngine._reset`` (``requestReset``, ResetRequested) must call ``mark_reset()`` of the acquirer so
  that the next start sends the hold again. The engine already calls it after the open (after *IDN?)
  and after every reconnect.
* The existing test ``tests/sweep/test_keeper_rules.py::test_fra_swp_13_no_probe_ratio_command_is_ever_sent``
  asserts that no PROBe command is sent ("owner decision pending"). The owner decision of 2026-12-24
  (FRA-ACQ-13) reverses it: that test goes red once the hold exists and must be retired or rewritten by
  the owner's change, not by the performer silently (this prober did not touch it).
"""
from __future__ import annotations

import re

from fra.contracts import ProbeRatio, SweepCommandCode
from fra.contracts.scpi_table import SCPI_TABLE

from .helpers import ACQUIRE_IDS, ST, cmd, rig

PROBE_RE = re.compile(r"PROB", re.IGNORECASE)


def _expected(*channels: int) -> list[str]:
    return [SCPI_TABLE["channelProbeSet"].command(channel=c, ratio=1) for c in channels]


def _probes(entries: list[tuple[str | None, str]]) -> list[tuple[int, str]]:
    return [(k, t) for k, (_, t) in enumerate(entries) if PROBE_RE.search(t)]


def _first_acquire(entries: list[tuple[str | None, str]]) -> int:
    return min(k for k, (i, _) in enumerate(entries) if i in ACQUIRE_IDS)


def test_fra_acq_13_open_order_identity_then_probe_hold_then_first_acquisition() -> None:
    with rig() as r:
        r.connect()
        r.start_and_wait()
        entries = r.entries_since(0)
        ids = [i for i, _ in entries]
        probes = _probes(entries)
        assert sorted(t for _, t in probes) == sorted(_expected(1, 2))
        assert ids.index("clearStatus") < ids.index("identify")
        assert ids.index("identify") < min(k for k, _ in probes)  # readIdentity -> holdProbeRatio
        assert max(k for k, _ in probes) < _first_acquire(entries)  # before the first acquisition
        assert r.sim.probe_ratio(1) == 1.0 and r.sim.probe_ratio(2) == 1.0


def test_fra_acq_13_the_hold_is_sent_once_per_open_not_per_point() -> None:
    with rig() as r:
        r.connect()
        r.start_and_wait()
        assert len(r.sink.points) == 6
        assert len(_probes(r.entries_since(0))) == 2


def test_fra_acq_13_x10_is_applied_in_software_the_scope_is_still_held_at_one() -> None:
    with rig(inputProbe=ProbeRatio.x10, outputProbe=ProbeRatio.x1) as r:
        r.connect()
        r.start_and_wait()
        texts = [t for _, t in _probes(r.entries_since(0))]
        assert sorted(texts) == sorted(_expected(1, 2))  # nothing but 1, from the table
        assert not any(PROBE_RE.search(t) for t in r.link.texts if t not in _expected(1, 2))


def test_fra_acq_13_after_resetrequested_the_hold_is_sent_again_before_the_next_acquisition() -> None:
    with rig() as r:
        r.connect()
        r.start_and_wait()
        n = len(r.statuses)
        r.post(cmd(SweepCommandCode.requestReset))
        assert r.wait_state(ST.ready, since=n)
        mark = r.mark()
        r.start_and_wait()
        entries = r.entries_since(mark)
        probes = _probes(entries)
        assert sorted(t for _, t in probes) == sorted(_expected(1, 2))
        assert max(k for k, _ in probes) < _first_acquire(entries)


def test_fra_acq_13_after_a_reconnect_the_hold_is_sent_again_before_the_next_acquisition() -> None:
    with rig() as r:
        r.connect()
        r.start_and_wait()
        n = len(r.statuses)
        r.post(cmd(SweepCommandCode.requestDisconnect))
        assert r.wait_state(ST.idle, since=n)
        mark = r.mark()
        r.connect()
        r.start_and_wait()
        entries = r.entries_since(mark)
        ids = [i for i, _ in entries]
        probes = _probes(entries)
        assert sorted(t for _, t in probes) == sorted(_expected(1, 2))
        assert ids.index("identify") < min(k for k, _ in probes)
        assert max(k for k, _ in probes) < _first_acquire(entries)


def test_fra_acq_13_every_probe_text_of_a_whole_session_is_probe_one_from_the_table() -> None:
    with rig() as r:
        r.connect()
        r.start_and_wait()
        n = len(r.statuses)
        r.post(cmd(SweepCommandCode.requestReset))
        assert r.wait_state(ST.ready, since=n)
        r.start_and_wait()
        texts = [t for _, t in _probes(r.entries_since(0))]
        assert texts and set(texts) <= set(_expected(1, 2))
        assert all(t.split()[-1] == "1" for t in texts)
