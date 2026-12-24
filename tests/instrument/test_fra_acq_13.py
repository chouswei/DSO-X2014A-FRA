"""FRA-ACQ-13 ScopeProbeHold (PROBE-1), acquisition level. Red first.

Desk text (FraModel.sysml ScopeProbeHold, desk pin d3dc0ff):
  FRA-ACQ-13 "After a successful link open and after any reset (*RST, ResetRequested or a reconnect),
  before the first acquisition, the acquisition shall set the scope's own probe ratio to 1 on both
  channels it uses (:CHANnel<n>:PROBe 1, Programmer's Guide p.248), so that the probe ratio is applied
  once, in software (FRA-ACQ-10)."
  VerifyScopeProbeHold: ":CHANnel<n>:PROBe 1 is sent for each of the two channels in use, and no other
  probe value is ever sent."

API THE PERFORMER MUST ADD (src only; no contract and no sim change is needed):
* ``fra.instrument.acquisition.ScopeAcquisition``: in the step that runs once after a link open and
  again after ``mark_reset()`` (the one that already sends the FRA-ACQ-12 acquire-mode setup), and
  before the first acquisition command, send ``SCPI_TABLE["channelProbeSet"].command(channel=n,
  ratio=1)`` for each of the two channels of the request (inputChannel, outputChannel), once per
  setup, never again at each point. The string comes from SCPI_TABLE (the entry and the sim handler
  ``_h_channelProbeSet`` exist already). The software scale (``probe_factor``) is unchanged.
"""
from __future__ import annotations

import pathlib
import re

import pytest

from fra.contracts import ProbeRatio, ScpiCommand
from fra.contracts.scpi_table import SCPI_TABLE, ReplyKind

from .helpers import (
    ACQUIRE_IDS,
    ScriptedLink,
    bench,
    drive_stimulus,
    make_acquisition,
    preamble_text,
    request,
    sine_codes,
)

PROBE_RE = re.compile(r"PROB", re.IGNORECASE)


def _probe_cmds(log: list[str]) -> list[str]:
    return [t for t in log if PROBE_RE.search(t)]


def _probe_ids(ids: list[str | None], log: list[str]) -> list[tuple[int, str | None, str]]:
    return [(k, i, t) for k, (i, t) in enumerate(zip(ids, log, strict=False)) if PROBE_RE.search(t)]


def _first_acquire(ids: list[str | None]) -> int:
    return min(k for k, i in enumerate(ids) if i in ACQUIRE_IDS)


def _expected(*channels: int) -> list[str]:
    return [SCPI_TABLE["channelProbeSet"].command(channel=c, ratio=1) for c in channels]


# ----- the table entry the strings come from (green today: nothing to add) ----------------------
def test_fra_acq_13_scpi_table_has_the_channel_probe_entry() -> None:
    entry = SCPI_TABLE["channelProbeSet"]
    assert entry.reply_kind is ReplyKind.none
    assert entry.command(channel=2, ratio=1) == ":CHANnel2:PROBe 1"  # PG p.248


def test_fra_acq_13_no_probe_literal_in_fra_instrument_source() -> None:
    """Every SCPI string comes from SCPI_TABLE: no ':PROBe' text in src/fra/instrument."""
    root = pathlib.Path(__file__).resolve().parents[2] / "src" / "fra" / "instrument"
    for f in root.glob("*.py"):
        assert "PROBe" not in f.read_text(), f.name


# ----- after the link open, before the first acquisition ----------------------------------------
def test_fra_acq_13_probe_one_on_both_channels_before_the_first_acquisition() -> None:
    with bench() as b:
        assert b.sim.probe_ratio(1) == 10.0 and b.sim.probe_ratio(2) == 10.0  # scope default after open
        drive_stimulus(b.sim, 1000.0)
        acq = make_acquisition(b.link)
        point, fault = acq.acquire(request())
        assert point is not None and fault is None
        ids, log = b.ids(), b.log()
        probes = _probe_ids(ids, log)
        assert sorted(t for _, _, t in probes) == sorted(_expected(1, 2))
        assert all(i == "channelProbeSet" for _, i, _ in probes)
        assert max(k for k, _, _ in probes) < _first_acquire(ids)  # before the first acquisition
        assert b.sim.probe_ratio(1) == 1.0 and b.sim.probe_ratio(2) == 1.0


def test_fra_acq_13_the_two_channels_in_use_are_the_requested_ones() -> None:
    link = ScriptedLink({3: sine_codes(1000, 10, 60), 4: sine_codes(1000, 10, 30)}, preamble_text())
    acq = make_acquisition(link)
    acq.acquire(request(inp=3, out=4))
    probes = _probe_cmds(link.sent)
    assert sorted(probes) == sorted(_expected(3, 4))  # both used channels, and no other
    first_acquire = min(k for k, t in enumerate(link.sent) if t.startswith(":DIG") or t.startswith(":SING"))
    assert max(k for k, t in enumerate(link.sent) if PROBE_RE.search(t)) < first_acquire


def test_fra_acq_13_swapped_channels_still_get_probe_one_on_each() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        make_acquisition(b.link).acquire(request(inp=2, out=1))
        assert sorted(_probe_cmds(b.log())) == sorted(_expected(1, 2))


def test_fra_acq_13_the_probe_command_is_sent_once_not_at_every_point() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        acq = make_acquisition(b.link)
        for _ in range(3):
            point, _fault = acq.acquire(request())
            assert point is not None
        assert len(_probe_cmds(b.log())) == 2  # one per channel, from the first point only


# ----- software scale does not change what the scope is told ------------------------------------
@pytest.mark.parametrize("probe", [ProbeRatio.x1, ProbeRatio.x10])
def test_fra_acq_13_the_scope_is_held_at_one_whatever_the_software_ratio(probe: ProbeRatio) -> None:
    """x10 is applied in software (FRA-ACQ-10); the scope itself is never told 10."""
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        acq = make_acquisition(b.link)
        acq.acquire(request(in_probe=probe, out_probe=probe))
        texts = _probe_cmds(b.log())
        assert texts and all(t.split()[-1] == "1" for t in texts)
        assert sorted(texts) == sorted(_expected(1, 2))


# ----- after any reset --------------------------------------------------------------------------
def test_fra_acq_13_probe_one_again_after_mark_reset_and_rst_before_the_next_acquisition() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        acq = make_acquisition(b.link)
        assert acq.acquire(request())[0] is not None
        # *RST: the scope goes back to its own probe setting (the simulator: 10)
        assert b.link.exchange(ScpiCommand(text=SCPI_TABLE["reset"].command(), expectsReply=False)).ok
        assert b.sim.probe_ratio(1) == 10.0 and b.sim.probe_ratio(2) == 10.0
        drive_stimulus(b.sim, 1000.0)
        acq.mark_reset()
        before = len(b.log())
        assert acq.acquire(request())[0] is not None
        ids, log = b.ids()[before:], b.log()[before:]
        probes = _probe_ids(ids, log)
        assert sorted(t for _, _, t in probes) == sorted(_expected(1, 2))
        assert max(k for k, _, _ in probes) < _first_acquire(ids)
        assert b.sim.probe_ratio(1) == 1.0 and b.sim.probe_ratio(2) == 1.0


def test_fra_acq_13_mark_reset_before_the_first_acquire_still_sends_exactly_one_pair() -> None:
    """The engine calls mark_reset() right after the open (and again after a reconnect)."""
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        acq = make_acquisition(b.link)
        acq.mark_reset()
        acq.mark_reset()
        assert acq.acquire(request())[0] is not None
        assert sorted(_probe_cmds(b.log())) == sorted(_expected(1, 2))


def test_fra_acq_13_a_reconnect_is_a_new_open_and_gets_the_hold_again() -> None:
    """A new link to a scope that is back at its own setting: a new acquirer (or mark_reset) and the
    first acquisition again sends PROBe 1 on both channels first."""
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        assert make_acquisition(b.link).acquire(request())[0] is not None
        first = len(_probe_cmds(b.log()))
        assert first == 2
        acq = make_acquisition(b.link)  # the sweep engine builds one per link, or calls mark_reset()
        acq.mark_reset()
        assert acq.acquire(request())[0] is not None
        assert len(_probe_cmds(b.log())) == first + 2


def test_fra_acq_13_no_probe_value_other_than_one_is_ever_sent() -> None:
    with bench() as b:
        drive_stimulus(b.sim, 1000.0)
        acq = make_acquisition(b.link)
        for probe in (ProbeRatio.x1, ProbeRatio.x10):
            acq.mark_reset()
            acq.acquire(request(in_probe=probe, out_probe=ProbeRatio.x1, averages=2))
        texts = _probe_cmds(b.log())
        assert len(texts) == 4
        assert {t.split()[-1] for t in texts} == {"1"}
